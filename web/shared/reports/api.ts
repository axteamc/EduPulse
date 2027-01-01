/** 생성·리포트·수신처·지원 대상 API(OpenAPI generate·generation·reports·report·edit·submit·approve·reject·clone·recipients·support). */

import type { Request } from "../../shared/http/client.ts";
import { createOrgApi } from "../../shared/http/orgApi.ts";
import {
  type Guard,
  isBoolean,
  isNumber,
  isText,
  listOf,
  nullable,
  oneOf,
  pageOf,
  type Shape,
  shape,
} from "../../shared/http/shape.ts";
import { isMetrics, isRisk, type Week } from "../analytics/api.ts";
import { isJudgment, isRate, lessonFields } from "../analytics/lessons.ts";

export const STATUSES = ["DRAFT", "PENDING", "APPROVED", "SENT", "REJECTED"] as const;
export type Status = (typeof STATUSES)[number];
export type Action = "submit" | "approve" | "reject" | "clone";

export const isStatus = oneOf(...STATUSES);
export const KINDS = ["ORG_SUMMARY", "PERSONAL_COACHING", "COURSE_IMPROVEMENT"] as const;
export type Kind = (typeof KINDS)[number];
const isKind = oneOf(...KINDS);
const isEvidence = shape({
  ...lessonFields,
  courseTitle: isText,
  judgment: isJudgment,
  notAdvanced: isRate,
  notAdvancedOthers: nullable(isRate),
  excerpts: listOf(isText),
});
/** 이행 전에 만든 근거에는 없는 항목. */
function optional<T>(guard: Guard<T>): Guard<T | undefined> {
  return (value): value is T | undefined => value === undefined || guard(value);
}
const isSupportType = oneOf("COURSE_PLAN", "RETURN");
const supportFields = {
  lastActive: nullable(isText),
  gapDays: nullable(isNumber),
  otherCourseActive: isBoolean,
};
const isSupportEvidence = shape({ type: isSupportType, ...supportFields });
const isSupportItem = shape({
  userId: isText,
  courseId: isText,
  type: nullable(isSupportType),
  ...supportFields,
  available: isBoolean,
  excludedReason: nullable(
    oneOf("COMPLETED", "ENDED", "RECENT", "REGULAR", "NOTICE_SENT", "NOTICE_OPEN", "NO_RECIPIENT", "CONSENT_REVOKED"),
  ),
});
const isComparison = shape({
  weekStart: isText,
  metrics: nullable(isMetrics),
  missing: nullable(oneOf("NO_WEEK", "NO_OBSERVED")),
});
const isSupportCounts = shape({ coursePlan: isNumber, return: isNumber, available: isNumber });
const isFacts = shape({
  batchId: isText,
  weekStart: isText,
  courseId: nullable(isText),
  metrics: isMetrics,
  personal: nullable(isRisk),
  metricVersion: isText,
  rendererVersion: isText,
  kind: optional(isKind),
  source: optional(nullable(oneOf("PROVIDED", "SIMULATED"))),
  lessons: optional(listOf(isEvidence)),
  teacherNote: optional(nullable(isText)),
  support: optional(isSupportEvidence),
  comparison: optional(isComparison),
  supportCounts: optional(isSupportCounts),
});
export const isReport = shape({
  reportId: isText,
  kind: isKind,
  version: isNumber,
  status: isStatus,
  authorId: isText,
  parentId: nullable(isText),
  recipientId: isText,
  recipientVersion: isNumber,
  /** 개인 코칭에만 있다. 이행 전 안내문이면 null이다. */
  subjectUserId: optional(nullable(isText)),
  facts: isFacts,
  body: isText,
  approvedAt: nullable(isText),
  sentAt: nullable(isText),
  rejectionReason: nullable(isText),
  deliveryId: nullable(isText),
  updatedAt: isText,
  /** 지금 이 서버에서 보내면 연습인가. */
  practice: isBoolean,
});
export const isChange = shape({ reportId: isText, version: isNumber, status: isStatus });
const isRecipient = shape({
  id: isText,
  version: isNumber,
  userId: nullable(isText),
  channel: oneOf("EMAIL", "SLACK"),
  maskedLabel: isText,
  available: isBoolean,
  /** 계정에 연결된 수신처인가. 기관 수신처인데 아니면 공용이다. */
  linkedAccount: isBoolean,
});
export const isGeneration = shape({
  id: isText,
  state: oneOf("QUEUED", "RUNNING", "SUCCEEDED", "FAILED"),
  errorCode: nullable(isText),
  reportId: nullable(isText),
});
const isTicket = shape({ id: isText });

export type Facts = Shape<typeof isFacts>;
export type LessonEvidence = Shape<typeof isEvidence>;
export type SupportEvidence = Shape<typeof isSupportEvidence>;
export type SupportItem = Shape<typeof isSupportItem>;
export type Report = Shape<typeof isReport>;
export type Change = Shape<typeof isChange>;
export type Recipient = Shape<typeof isRecipient>;
export type Generation = Shape<typeof isGeneration>;

export interface GenerateInput {
  kind: Kind;
  batchId: string;
  weekStart: string;
  courseId: string | null;
  recipientId: string;
  recipientVersion: number;
  /** 강의 개선에만 보낸다. */
  teacherNote?: string;
}

export interface ReportFilter {
  status: Status | null;
  kind: Kind | null;
  weekStart: string | null;
}

export function createReportsApi(request: Request, orgId: string) {
  const { get, write } = createOrgApi(request, orgId);

  return {
    generate: (input: GenerateInput, key: string, signal: AbortSignal) =>
      write(isTicket, "POST", "/generations", input, key, signal),
    /** userId가 null이면 기관 수신처만, 있으면 그 사람의 수신처만 온다. */
    recipients: (userId: string | null, cursor: string | null, signal: AbortSignal) =>
      get(pageOf(isRecipient), "/recipients", { userId, limit: "100", cursor }, signal),
    /** 지원 판정 목록. available이 "true"면 지금 안내할 수 있는 사람만 온다. */
    support: (
      week: Week,
      filter: { courseId: string | null; type: SupportEvidence["type"] | null; available: "true" | null },
      cursor: string | null,
      signal: AbortSignal,
    ) => get(pageOf(isSupportItem), "/support", { ...week, ...filter, cursor }, signal),
  };
}

export type ReportsApi = ReturnType<typeof createReportsApi>;
