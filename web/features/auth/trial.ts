/** 체험 링크. 시연판(VITE_SIGNUP=1)에서 링크를 받은 사람은 가입하지 않고 바로 들어온다. */

import { SIGNUP } from "./signup.ts";

/** 가상 자료만 쓰는 시연판인가. 보내기가 연습인지는 서버가 practice로 알려 준다. */
export const DEMO = SIGNUP;

const PLACE = "edupulse-trial";
export type TrialRole = "REQUESTER" | "APPROVER";

/** 주소의 # 뒤에 있던 입장 코드. 서버 기록에 남지 않고 이 탭에서만 기억한다. */
export function rememberTrial(hash: string): string | null {
  const code = new URLSearchParams(hash.replace(/^#/, "")).get("key");
  if (code !== null && code !== "") sessionStorage.setItem(PLACE, code);
  return trialCode();
}

export const trialCode = () => (DEMO ? sessionStorage.getItem(PLACE) : null);
