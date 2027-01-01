/** 로그인 세션. 토큰은 이 모듈의 메모리에만 있고 새로고침하면 사라진다. */

import { isRecord, readJson, REQUEST_TIMEOUT_MS, send } from "../../shared/http/errors.ts";

const ROLES = ["REQUESTER", "APPROVER", "ADMIN"] as const;
export type Role = (typeof ROLES)[number];

/** W2~W4 화면이 받는 세션. generation은 로그인·기관 변경·종료마다 커진다. */
export interface Session {
  readonly actorId: string;
  readonly role: Role;
  /** 관리자가 아직 기관을 고르지 않았으면 null. */
  readonly orgId: string | null;
  readonly accessToken: string;
  readonly generation: number;
}

export interface SessionState {
  readonly session: Session | null;
  readonly ended: "expired" | "signed-out" | null;
  /** 만료 전과 같은 계정이거나 이전 계정을 모른다. 보던 주소로 돌아가도 된다. */
  readonly resumed: boolean;
}

interface Dependencies {
  fetch: typeof fetch;
  now: () => number;
  setTimer: (run: () => void, delay: number) => number;
  clearTimer: (id: number) => void;
}

interface LoginResult {
  accessToken: string;
  expiresAt: number;
  account: { id: string; orgId: string | null; role: Role };
}

function parseLogin(body: unknown): LoginResult | null {
  if (!isRecord(body) || !isRecord(body.account)) return null;
  const { id, orgId } = body.account;
  const role = ROLES.find((name) => isRecord(body.account) && name === body.account.role);
  const expiresAt = typeof body.expiresAt === "string" ? Date.parse(body.expiresAt) : Number.NaN;
  if (typeof body.accessToken !== "string" || typeof id !== "string" || role === undefined) return null;
  if (Number.isNaN(expiresAt) || (orgId !== null && typeof orgId !== "string")) return null;
  // 소속 없는 직원은 없다. 관리자만 orgId가 null이다.
  if ((role === "ADMIN") !== (orgId === null)) return null;
  return { accessToken: body.accessToken, expiresAt, account: { id, orgId, role } };
}

export function createSessionStore({ fetch: fetcher, now, setTimer, clearTimer }: Dependencies) {
  let state: SessionState = { session: null, ended: null, resumed: true };
  let generation = 0;
  let controller = new AbortController();
  let deadline = Infinity;
  let timer: number | undefined;
  let login: AbortController | undefined;
  /** 만료로 끝난 계정과 기관. 같은 계정이 다시 로그인할 때만 쓴다. */
  let expired: { actorId: string; orgId: string | null } | null = null;
  const listeners = new Set<() => void>();

  /** 세대를 올리고 진행 중 요청을 끊은 뒤 알린다. 상태를 바꾸는 길은 이것 하나다. */
  function advance(next: Omit<SessionState, "session">, session: Omit<Session, "generation"> | null) {
    generation += 1;
    controller.abort(new DOMException("세션이 바뀌었다", "AbortError"));
    controller = new AbortController();
    state = { ...next, session: session && { ...session, generation } };
    for (const listener of [...listeners]) listener();
  }

  function stopTimer() {
    if (timer !== undefined) clearTimer(timer);
    timer = undefined;
    deadline = Infinity;
  }

  function end(ended: "expired" | "signed-out") {
    if (state.session === null) return;
    const { actorId, orgId } = state.session;
    stopTimer();
    expired = ended === "expired" ? { actorId, orgId } : null;
    advance({ ended, resumed: true }, null);
  }

  const expire = () => {
    end("expired");
  };

  /**
   * 벽시계로 만료를 확인한다. 절전하면 타이머가 멈추므로 화면 복귀와 요청 때 부른다.
   * 타이머는 벽시계와 무관하게 흐르므로 울리면 시각을 다시 묻지 않고 끝낸다.
   */
  function check() {
    if (now() >= deadline) expire();
  }

  const signIn = (email: string, password: string) => open("/api/v1/auth/login", { email, password });

  /** 체험 링크로 들어온다. 시연판 서버에만 있는 길이다. */
  const enterTrial = (code: string, role: string) => open("/api/v1/trial", { code, role });

  async function open(path: string, body: Record<string, string>): Promise<void> {
    login?.abort(new DOMException("새 로그인이 시작됐다", "AbortError"));
    const attempt = new AbortController();
    login = attempt;
    const response = await send(fetcher, path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      cache: "no-store",
      signal: AbortSignal.any([attempt.signal, AbortSignal.timeout(REQUEST_TIMEOUT_MS)]),
    });
    const { accessToken, expiresAt, account } = await readJson(response, parseLogin);
    attempt.signal.throwIfAborted();
    // 이 PC의 시계가 틀려도 남은 시간은 맞도록 서버 시각끼리 뺀다.
    const served = Date.parse(response.headers.get("Date") ?? "");
    const lifetime = expiresAt - (Number.isNaN(served) ? now() : served);
    const resumed = expired === null || expired.actorId === account.id;
    const orgId = account.role === "ADMIN" && resumed ? (expired?.orgId ?? null) : account.orgId;
    expired = null;
    stopTimer();
    deadline = now() + lifetime;
    timer = setTimer(expire, lifetime);
    advance({ ended: null, resumed }, { actorId: account.id, role: account.role, orgId, accessToken });
  }

  function selectOrg(orgId: string) {
    const { session } = state;
    if (session?.role !== "ADMIN") throw new Error("관리자만 기관을 고른다");
    if (session.orgId === orgId) return;
    advance({ ended: null, resumed: state.resumed }, { ...session, orgId });
  }

  function subscribe(listener: () => void) {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  }

  return {
    getState: () => state,
    getSession: () => state.session,
    signal: () => controller.signal,
    subscribe,
    signIn,
    enterTrial,
    signOut: () => {
      end("signed-out");
    },
    expire,
    check,
    selectOrg,
  };
}
