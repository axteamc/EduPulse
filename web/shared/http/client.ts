import { ApiError, send } from "./errors.ts";

/** 요청에 필요한 세션의 최소 모양. features/auth/session.ts가 제공한다. */
export interface RequestSession {
  check(): void;
  getSession(): { readonly accessToken: string; readonly generation: number } | null;
  /** 지금 세대가 끝나면(로그아웃·만료·기관 변경) 중단되는 신호. */
  signal(): AbortSignal;
  expire(): void;
}

export type Request = (path: string, init?: RequestInit) => Promise<Response>;

function isAppPath(path: string): boolean {
  return path.startsWith("/api/v1/") || path === "/config/organizations";
}

/**
 * 인증 헤더를 붙이는 공통 전송. 401이면 세션을 끝내고, 그 사이 세션이나 기관이 바뀐 응답은
 * AbortError로 버린다. 그 밖의 상태는 Response 그대로 돌려준다.
 */
export function createRequest(source: RequestSession, fetcher: typeof fetch): Request {
  return async (path, init = {}) => {
    if (!isAppPath(path)) throw new TypeError(`앱 밖의 주소: ${path}`);
    source.check();
    const session = source.getSession();
    if (session === null) throw new ApiError(401, "INVALID_TOKEN");
    const headers = new Headers(init.headers);
    headers.set("Authorization", `Bearer ${session.accessToken}`);
    const signals = init.signal ? [source.signal(), init.signal] : [source.signal()];
    const response = await send(fetcher, path, {
      ...init,
      headers,
      cache: "no-store",
      signal: AbortSignal.any(signals),
    });
    const stale = () => source.getSession()?.generation !== session.generation;
    if (!stale() && response.status === 401) source.expire();
    if (stale()) throw new DOMException("이전 세션의 응답", "AbortError");
    return response;
  };
}
