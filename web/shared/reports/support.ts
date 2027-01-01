/** 학습자 지원의 유형과 제외 사유를 화면 문구로 바꾼다(FR-13 §2~3). */

import { fullDate } from "../../shared/format.ts";
import type { SupportEvidence, SupportItem } from "./api.ts";

export const SUPPORT_NAMES: Record<SupportEvidence["type"], string> = {
  COURSE_PLAN: "계속 들을지 묻는 안내",
  RETURN: "다시 시작을 돕는 안내",
};

/** 표와 필터에 쓰는 짧은 이름. */
export const TYPE_NAMES: Record<SupportEvidence["type"], string> = {
  COURSE_PLAN: "계속 들을지 묻기",
  RETURN: "다시 시작 돕기",
};

const REASONS: Record<Exclude<NonNullable<SupportItem["excludedReason"]>, "NOTICE_OPEN">, string> = {
  COMPLETED: "이미 끝까지 들은 강의예요.",
  ENDED: "수강이 끝났거나 쉬고 있는 강의예요.",
  RECENT: "최근 7일 안에 학습했어요.",
  REGULAR: "평소 학습하던 간격 안이에요.",
  NOTICE_SENT: "최근 14일 안에 보낸 안내가 있어요.",
  NO_RECIPIENT: "등록된 이메일이 없어요.",
  CONSENT_REVOKED: "수신 동의를 철회했어요.",
};

/** 안내할 수 없는 이유. 진행 중인 안내는 누가 만들었는지 알리지 않는다. */
export function excludedText({ excludedReason, lastActive }: SupportItem): string | null {
  if (excludedReason === null) return null;
  if (excludedReason === "NOTICE_OPEN") return "이미 진행 중인 안내가 있어요";
  const fresh = excludedReason === "RECENT" && lastActive === null;
  return `지금은 안내할 수 없어요. ${fresh ? "수강을 시작한 지 7일이 지나지 않았어요." : REASONS[excludedReason]}`;
}

export const otherCourse = (active: boolean) => `다른 강의 학습 ${active ? "있음" : "없음"}`;

export function activity({ lastActive, gapDays, otherCourseActive }: Omit<SupportEvidence, "type">): string {
  const seen = lastActive === null ? ["학습 기록 없음"] : [`마지막 학습일 ${fullDate(lastActive)}`, `${gapDays}일째 쉬는 중`];
  return [...seen, otherCourse(otherCourseActive)].join(" · ");
}

/** 한 사람의 여러 강좌를 하나로 합친다. 대상 강좌가 있으면 그 가운데, 없으면 전체에서 가장 최근 것이다. */
export function mergeCourses(rows: readonly SupportItem[]): SupportItem | null {
  const targets = rows.filter((row) => row.type !== null);
  const [first, ...rest] = targets.length > 0 ? targets : rows;
  if (first === undefined) return null;
  return rest.reduce((top, row) => ((row.lastActive ?? "") > (top.lastActive ?? "") ? row : top), first);
}
