/** 저장 전 문안. 이 탭의 메모리에만 있고 브라우저 저장소에는 쓰지 않는다. */

import { useSyncExternalStore } from "react";

export interface Unsaved {
  /** 고치기 시작한 리포트 버전. 지금 버전과 다르면 충돌이다. */
  base: number;
  text: string;
}

function warn(event: BeforeUnloadEvent) {
  event.preventDefault();
}

export function createUnsavedStore() {
  let entries: ReadonlyMap<string, Unsaved> = new Map();
  let owner: string | null = null;
  const listeners = new Set<() => void>();

  function replace(next: ReadonlyMap<string, Unsaved>) {
    entries = next;
    if (next.size > 0) window.addEventListener("beforeunload", warn);
    else window.removeEventListener("beforeunload", warn);
    for (const listener of [...listeners]) listener();
  }

  return {
    subscribe: (listener: () => void) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    getAll: () => entries,
    /** null이면 지운다. */
    set: (id: string, value: Unsaved | null) => {
      const next = new Map(entries);
      if (value === null) next.delete(id);
      else next.set(id, value);
      replace(next);
    },
    /** 계정·기관·역할이 바뀌었으면 이전 문안을 지운다. */
    claim: (next: string | null) => {
      if (owner !== next && entries.size > 0) replace(new Map());
      owner = next;
    },
  };
}

export type UnsavedStore = ReturnType<typeof createUnsavedStore>;

export function useUnsaved(store: UnsavedStore, id: string): Unsaved | null {
  return useSyncExternalStore(store.subscribe, store.getAll).get(id) ?? null;
}

export const reasonKey = (reportId: string) => `${reportId}:reason`;
export const evidenceKey = (reportId: string) => `${reportId}:evidence`;
