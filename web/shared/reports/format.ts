import { weekFullRange, weekRange } from "../../shared/format.ts";
import type { Facts, Kind, Recipient, Report, Status } from "./api.ts";

export const KIND_NAMES: Record<Kind, string> = {
  ORG_SUMMARY: "기관 주간 보고",
  PERSONAL_COACHING: "학습자 안내",
  COURSE_IMPROVEMENT: "강의 개선",
};
export const kindName = (report: Report) => KIND_NAMES[report.kind];
export const scopeName = (facts: Facts) => (facts.courseId === null ? "전체 강의" : `강의 ${facts.courseId}`);

/** 제목과 확인 창에 쓰는 짧은 주. 연도는 제목 아래에 있다. */
export const weekName = (facts: Facts) => weekRange(facts.weekStart);

export const weekFull = (facts: Facts) => weekFullRange(facts.weekStart);

/** 학습자 번호를 사람이 읽는 이름으로. 예: O1-U00012 → 학습자 12번 */
export function learnerName(userId: string): string {
  const [, number] = /-U0*(\d+)$/.exec(userId) ?? [];
  return number === undefined ? userId : `학습자 ${number}번`;
}

/** 안내받는 학습자. 이행 전 안내문은 근거에만 있다. */
export const learnerOf = (report: Report) => report.subjectUserId ?? report.facts.personal?.userId ?? null;

/** 목록·확인 창에서 받는 사람을 가리키는 말. 이름을 모르면 null이다. */
export function recipientName(report: Report, recipients: readonly Recipient[]): string | null {
  const found = recipients.find((recipient) => recipient.id === report.recipientId);
  const learner = learnerOf(report);
  return found?.maskedLabel ?? (learner === null ? null : learnerName(learner));
}

export const STATUS_NAMES: Record<Status, string> = {
  DRAFT: "작성 중",
  PENDING: "승인 대기",
  APPROVED: "승인됨",
  SENT: "보냄",
  REJECTED: "수정 요청",
};

export const STATUS_TAGS: Record<Status, string> = {
  DRAFT: "tag",
  PENDING: "tag accent",
  APPROVED: "tag ink",
  SENT: "tag line",
  REJECTED: "tag dashed",
};
