import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "./errors.ts";
import type { Page } from "./shape.ts";
import { withTimeout } from "./useLoad.ts";

export type LoadPage<T> = (cursor: string | null, signal: AbortSignal) => Promise<Page<T>>;

interface List<T> {
  load: LoadPage<T>;
  attempt: number;
  items: T[];
  next: string | null;
  /** 첫 페이지나 다음 페이지를 받지 못한 이유. 이미 받은 행은 남긴다. */
  error: unknown;
}

export interface Pages<T> {
  status: "loading" | "ok" | "failed";
  items: T[];
  hasMore: boolean;
  loadingMore: boolean;
  /** 다음 페이지 실패. 첫 페이지 실패는 status가 failed다. */
  error: unknown;
  more: () => void;
  reload: () => void;
}

const NONE: never[] = [];

/** 커서 목록. load가 바뀌면 첫 페이지부터 다시 받고 이전 조건의 늦은 응답은 버린다. */
export function usePages<T>(load: LoadPage<T> | null): Pages<T> {
  const [attempt, setAttempt] = useState(0);
  const [list, setList] = useState<List<T> | null>(null);
  /** 다음 페이지를 기다리는 목록. 조건을 바꿨다 돌아오면 새 목록이라 이전 대기가 남지 않는다. */
  const [asking, setAsking] = useState<List<T> | null>(null);
  const scope = useRef<AbortController | null>(null);
  const busy = useRef(false);

  useEffect(() => {
    if (load === null) return;
    const controller = new AbortController();
    scope.current = controller;
    busy.current = false;
    const settle = (part: Pick<List<T>, "items" | "next" | "error">) => {
      if (!controller.signal.aborted) setList({ load, attempt, ...part });
    };
    load(null, withTimeout(controller.signal)).then(
      (page) => {
        settle({ items: page.items, next: page.nextCursor, error: null });
      },
      (error: unknown) => {
        settle({ items: [], next: null, error });
      },
    );
    return () => {
      controller.abort();
    };
  }, [load, attempt]);

  const reload = useCallback(() => {
    setAttempt((current) => current + 1);
  }, []);

  const current = list !== null && list.load === load && list.attempt === attempt ? list : null;

  function more() {
    const controller = scope.current;
    if (current === null || current.next === null || controller === null || busy.current) return;
    const { next } = current;
    busy.current = true;
    setAsking(current);
    const settle = (change: (before: List<T>) => List<T>) => {
      if (controller.signal.aborted) return;
      busy.current = false;
      setAsking(null);
      setList((before) => before && change(before));
    };
    current.load(next, withTimeout(controller.signal)).then(
      (page) => {
        settle((before) => ({
          ...before,
          items: [...before.items, ...page.items],
          next: page.nextCursor,
          error: null,
        }));
      },
      (error: unknown) => {
        // 커서를 더 쓸 수 없으면 다음 페이지가 아니라 처음부터 받아야 한다.
        if (error instanceof ApiError && error.code === "INVALID_CURSOR") {
          settle((before) => ({ ...before, items: [], next: null, error }));
        } else {
          settle((before) => ({ ...before, error }));
        }
      },
    );
  }

  const failed = current !== null && current.error !== null && current.next === null;
  return {
    status: current === null ? "loading" : failed ? "failed" : "ok",
    items: current?.items ?? NONE,
    hasMore: current !== null && current.next !== null,
    loadingMore: current !== null && asking === current,
    error: current?.error ?? null,
    more,
    reload,
  };
}
