import { isRecord } from "../shared/http/errors.ts";

/**
 * 방문 기록 한 칸이 어느 기관의 것인가. 기관을 바꿔도 앞의 기록에는 이전 기관의 배치·강좌 ID가
 * 남는다. 새로고침 뒤에도 알 수 있게 기관 ID를 그 칸의 history.state에 적는다.
 */
function entry(): Record<string, unknown> {
  const state: unknown = window.history.state;
  return isRecord(state) ? state : {};
}

/** key는 React Router의 location.key. 그 사이 다른 칸으로 옮겼으면 적지 않는다. */
export function claimEntry(key: string, orgId: string): void {
  const state = entry();
  if ((state.key ?? "default") === key) window.history.replaceState({ ...state, orgId }, "");
}

/** 뒤로·앞으로 이동한 지금 칸이 다른 기관의 것인가. 주인이 적히지 않은 칸도 다른 기관으로 본다. */
export function isForeignEntry(orgId: string | null): boolean {
  return orgId !== null && entry().orgId !== orgId;
}
