import { useEffect, useRef, useState } from "react";
import { ApiError, describeFailure } from "../../shared/http/errors.ts";
import { withTimeout } from "../../shared/http/useLoad.ts";
import type { Week } from "../../shared/analytics/api.ts";
import type { GenerateInput, Recipient, ReportsApi } from "../../shared/reports/api.ts";

/** 안내를 요청할 사람과 그 사람의 강좌. */
export interface Target {
  userId: string;
  courseId: string;
}

export interface Result extends Target {
  state: "waiting" | "sending" | "accepted" | "open" | "failed";
  message: string;
}

const MESSAGES = {
  waiting: "기다리는 중이에요",
  sending: "요청하는 중이에요",
  accepted: "초안을 만들고 있어요",
  open: "이미 진행 중인 안내가 있어요",
} as const;

/** 그 사람의 첫 번째 사용 가능한 이메일. */
async function firstMail(api: ReportsApi, userId: string, signal: AbortSignal): Promise<Recipient | null> {
  let cursor: string | null = null;
  do {
    const page = await api.recipients(userId, cursor, withTimeout(signal));
    const found = page.items.find(({ channel, available }) => channel === "EMAIL" && available);
    if (found !== undefined) return found;
    cursor = page.nextCursor;
  } while (cursor !== null);
  return null;
}

/**
 * 고른 사람에게 한 명씩 차례로 초안을 요청한다. 앞 요청의 답을 받아야 다음 사람으로 넘어간다.
 * 화면을 떠나거나 조건(scope)을 바꾸면 남은 사람은 요청하지 않는다. 같은 요청을 다시 보낼 때는 그 사람의 멱등 키를 다시 쓴다.
 */
export function useBulkDrafts(api: ReportsApi, week: Week | null, onDone: () => void, scope: string) {
  const [results, setResults] = useState<readonly Result[]>([]);
  const [running, setRunning] = useState(false);
  // 조건이 바뀌면 이전 조건의 결과를 남기지 않는다.
  const [owner, setOwner] = useState(scope);
  if (owner !== scope) {
    setOwner(scope);
    setResults([]);
    setRunning(false);
  }
  const current = useRef<AbortController | null>(null);
  const keys = useRef(new Map<string, { intent: string; key: string }>());

  useEffect(
    () => () => {
      current.current?.abort();
      current.current = null;
    },
    [scope],
  );

  function settle(userId: string, state: Result["state"], message?: string) {
    setResults((before) =>
      before.map((each) =>
        each.userId === userId ? { ...each, state, message: message ?? (state === "failed" ? "" : MESSAGES[state]) } : each,
      ),
    );
  }

  async function request({ userId, courseId }: Target, chosen: Week, signal: AbortSignal) {
    const gone = () => signal.aborted;
    settle(userId, "sending");
    try {
      const mail = await firstMail(api, userId, signal);
      if (gone()) return;
      if (mail === null) {
        settle(userId, "failed", "등록된 이메일이 없어요.");
        return;
      }
      const input: GenerateInput = {
        kind: "PERSONAL_COACHING",
        ...chosen,
        courseId,
        recipientId: mail.id,
        recipientVersion: mail.version,
      };
      const intent = JSON.stringify(input);
      const last = keys.current.get(userId);
      const key = last?.intent === intent ? last.key : crypto.randomUUID();
      keys.current.set(userId, { intent, key });
      await api.generate(input, key, withTimeout(signal));
      if (gone()) return;
      settle(userId, "accepted");
    } catch (error) {
      if (gone()) return;
      // 수신처가 그 사이 바뀐 409는 다시 시도하면 새 수신처로 요청한다.
      const open = error instanceof ApiError && error.status === 409 && error.code !== "RECIPIENT_CHANGED";
      if (open) settle(userId, "open");
      else settle(userId, "failed", describeFailure(error).message);
    }
  }

  async function run(targets: readonly Target[]) {
    if (current.current !== null || week === null) return;
    const controller = new AbortController();
    current.current = controller;
    setRunning(true);
    for (const target of targets) {
      await request(target, week, controller.signal);
      if (controller.signal.aborted) return;
    }
    current.current = null;
    setRunning(false);
    onDone();
  }

  return {
    results,
    running,
    accepted: results.filter(({ state }) => state === "accepted").length,
    start: (targets: readonly Target[]) => {
      if (current.current !== null) return;
      keys.current.clear();
      setResults(targets.map((target) => ({ ...target, state: "waiting", message: MESSAGES.waiting })));
      void run(targets);
    },
    retry: (target: Target) => void run([target]),
  };
}

export type BulkDrafts = ReturnType<typeof useBulkDrafts>;
