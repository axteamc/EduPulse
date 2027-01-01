import { useEffect, useState } from "react";
import { type Load, withTimeout } from "./useLoad.ts";

const POLL_MS = 2000;
/** 이 시간이 지나면 자동 확인을 멈추고 직접 확인하게 한다(API 정의서 "적재와 분석" 2). */
const POLL_LIMIT_MS = 60_000;

export interface Polling<T> {
  /** 지금 load로 받은 가장 최근 값. */
  data: T | null;
  /** 끝나기 전에 자동 확인을 멈췄다. error가 있으면 실패해서다. */
  stopped: boolean;
  error: unknown;
  resume: () => void;
}

/**
 * finished가 참인 값을 받을 때까지 2초마다 load를 부른다. load와 finished는 고정한 함수를 준다.
 * load가 바뀌면 이전 값과 늦은 응답을 버리고 다시 시작한다. 확인을 멈춰도 서버 작업은 계속된다.
 */
export function usePolling<T>(load: Load<T> | null, finished: (data: T) => boolean): Polling<T> {
  const [answer, setAnswer] = useState<{ load: Load<T>; data: T } | null>(null);
  const [halt, setHalt] = useState<{ load: Load<T>; error: unknown } | null>(null);
  const stopped = halt !== null && halt.load === load;

  useEffect(() => {
    if (load === null || stopped) return;
    const controller = new AbortController();
    const { signal } = controller;
    let timer = 0;
    const limit = window.setTimeout(() => {
      setHalt({ load, error: null });
    }, POLL_LIMIT_MS);
    async function check(ask: Load<T>) {
      // 보고 있지 않은 탭은 요청하지 않고 다음 차례를 기다린다.
      if (!document.hidden) {
        try {
          const data = await ask(withTimeout(signal));
          if (signal.aborted) return;
          setAnswer({ load: ask, data });
          if (finished(data)) {
            window.clearTimeout(limit);
            return;
          }
        } catch (error) {
          if (!signal.aborted) setHalt({ load: ask, error });
          return;
        }
      }
      timer = window.setTimeout(() => void check(ask), POLL_MS);
    }
    void check(load);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      window.clearTimeout(limit);
    };
  }, [load, stopped, finished]);

  return {
    data: answer !== null && answer.load === load ? answer.data : null,
    stopped,
    error: stopped ? halt.error : null,
    resume: () => {
      setHalt(null);
    },
  };
}
