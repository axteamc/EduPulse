import { useEffect, useRef, useState } from "react";
import { withTimeout } from "./useLoad.ts";

export type Send = <T>(intent: string, run: (key: string, signal: AbortSignal) => Promise<T>) => Promise<T | null>;

/**
 * 쓰기 요청 하나씩. 보내는 중이거나 그 사이 화면을 떠났으면 null이다.
 * 결과를 모르는 실패 뒤에 같은 의도를 다시 보내면 같은 멱등 키를 쓴다.
 */
export function useSend(): { sending: boolean; send: Send } {
  const [sending, setSending] = useState(false);
  const last = useRef<{ intent: string; key: string } | null>(null);
  const current = useRef<AbortController | null>(null);

  useEffect(
    () => () => {
      current.current?.abort();
      current.current = null;
    },
    [],
  );

  const send: Send = async (intent, run) => {
    if (current.current !== null) return null;
    const controller = new AbortController();
    current.current = controller;
    const key = last.current?.intent === intent ? last.current.key : crypto.randomUUID();
    last.current = { intent, key };
    setSending(true);
    try {
      const result = await run(key, withTimeout(controller.signal));
      if (controller.signal.aborted) return null;
      last.current = null;
      return result;
    } catch (error) {
      if (controller.signal.aborted) return null;
      throw error;
    } finally {
      if (current.current === controller) {
        current.current = null;
        setSending(false);
      }
    }
  };
  return { sending, send };
}
