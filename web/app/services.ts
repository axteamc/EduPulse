/** 앱에 하나뿐인 세션과 전송. 화면은 여기서 가져다 쓴다. */

import { useSyncExternalStore } from "react";
import { createSessionStore } from "../features/auth/session.ts";
import { createUnsavedStore } from "../shared/unsaved.ts";
import { createRequest } from "../shared/http/client.ts";

const browserFetch: typeof fetch = (input, init) => window.fetch(input, init);

export const sessions = createSessionStore({
  fetch: browserFetch,
  now: () => Date.now(),
  setTimer: (run, delay) => window.setTimeout(run, delay),
  clearTimer: (id) => {
    window.clearTimeout(id);
  },
});

export const request = createRequest(sessions, browserFetch);

/** 저장 전 문안. 만료 뒤 같은 계정이 돌아오면 남아 있고, 로그아웃하거나 계정·기관·역할이 바뀌면 지운다. */
export const unsaved = createUnsavedStore();
sessions.subscribe(() => {
  const { session, ended } = sessions.getState();
  if (session !== null) unsaved.claim(`${session.actorId} ${session.orgId ?? ""} ${session.role}`);
  else if (ended === "signed-out") unsaved.claim(null);
});

// 절전이나 뒤로가기 캐시에서 돌아오면 타이머를 기다리지 않고 만료를 확인한다.
document.addEventListener("visibilitychange", sessions.check);
window.addEventListener("pageshow", sessions.check);

export function useSessionState() {
  return useSyncExternalStore(sessions.subscribe, sessions.getState);
}
