import { useCallback, useEffect, useState } from "react";
import { REQUEST_TIMEOUT_MS } from "./errors.ts";

export type Load<T> = (signal: AbortSignal) => Promise<T>;

export type Loaded<T> =
  | { status: "loading" }
  | { status: "ok"; data: T }
  | { status: "failed"; error: unknown };

type Result<T> = { load: Load<T>; attempt: number; value: Loaded<T> };

const LOADING = { status: "loading" } as const;

export function withTimeout(signal: AbortSignal): AbortSignal {
  return AbortSignal.any([signal, AbortSignal.timeout(REQUEST_TIMEOUT_MS)]);
}

/**
 * load가 바뀔 때마다 다시 부른다. load는 useMemo·useCallback으로 고정한다. null이면 기다린다.
 * 결과에 load를 함께 두어 이전 조건의 자료를 새 조건의 자료로 보이지 않는다.
 */
export function useLoad<T>(load: Load<T> | null): { state: Loaded<T>; reload: () => void } {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<Result<T> | null>(null);

  useEffect(() => {
    if (load === null) return;
    const controller = new AbortController();
    const settle = (value: Loaded<T>) => {
      if (!controller.signal.aborted) setResult({ load, attempt, value });
    };
    load(withTimeout(controller.signal)).then(
      (data) => {
        settle({ status: "ok", data });
      },
      (error: unknown) => {
        settle({ status: "failed", error });
      },
    );
    return () => {
      controller.abort();
    };
  }, [load, attempt]);

  const reload = useCallback(() => {
    setAttempt((current) => current + 1);
  }, []);
  const current = result !== null && result.load === load && result.attempt === attempt;
  return { state: current ? result.value : LOADING, reload };
}
