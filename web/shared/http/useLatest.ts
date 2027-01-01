import { useState } from "react";
import { type Load, type Loaded, useLoad } from "./useLoad.ts";

/** 다시 받는 동안과 실패한 뒤에도 마지막으로 받은 값을 남긴다. 다른 대상이면 key로 새로 만든다. */
export function useLatest<T>(load: Load<T> | null): { data: T | null; state: Loaded<T>; reload: () => void } {
  const { state, reload } = useLoad(load);
  const [data, setData] = useState<T | null>(null);
  if (state.status === "ok" && state.data !== data) setData(state.data);
  return { data: state.status === "ok" ? state.data : data, state, reload };
}
