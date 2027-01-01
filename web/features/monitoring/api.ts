/** 이력·모델 호출 API(OpenAPI audit·auditSummary·calls·usage). */

import type { Request } from "../../shared/http/client.ts";
import { createOrgApi } from "../../shared/http/orgApi.ts";
import { isNumber, isText, nullable, oneOf, pageOf, type Shape, shape } from "../../shared/http/shape.ts";
import { isStatus } from "../../shared/reports/api.ts";
import { keepAmounts } from "./cost.ts";
import type { Conditions, Period } from "./period.ts";

const isAudit = shape({
  reportId: isText,
  version: isNumber,
  actorId: nullable(isText),
  action: isText,
  beforeStatus: nullable(isStatus),
  afterStatus: isStatus,
  reason: nullable(isText),
  recordedAt: isText,
  requestId: isText,
});
const isAuditSummary = shape({
  records: isNumber,
  accepted: isNumber,
  rejected: isNumber,
  retried: isNumber,
  exhausted: isNumber,
  unresolved: isNumber,
  unresolvedReportId: nullable(isText),
});
const isCall = shape({
  id: isText,
  generationId: isText,
  model: isText,
  templateVersion: isText,
  safeInput: isText,
  safeOutput: nullable(isText),
  tokensIn: nullable(isNumber),
  tokensOut: nullable(isNumber),
  costUsd: nullable(isText),
  startedAt: isText,
  latencyMs: nullable(isNumber),
  result: oneOf("STARTED", "OK", "ERROR", "TIMEOUT", "INVALID"),
  errorCode: nullable(isText),
});
const isUsage = shape({ calls: isNumber, knownCostUsd: isText, unknownCostCount: isNumber });

export type Audit = Shape<typeof isAudit>;
export type AuditSummary = Shape<typeof isAuditSummary>;
export type Call = Shape<typeof isCall>;
export type Usage = Shape<typeof isUsage>;

/** KST 달력 날짜의 시작 시각. */
const midnight = (date: string) => `${date}T00:00:00+09:00`;
const range = ({ from, until }: Period) => ({ from: midnight(from), until: midnight(until) });

export function createMonitoringApi(request: Request, orgId: string) {
  const { get } = createOrgApi(request, orgId);
  const query = ({ reportId, ...period }: Conditions) => ({
    ...range(period),
    reportId: reportId === "" ? null : reportId,
  });
  return {
    audit: (conditions: Conditions, cursor: string | null, signal: AbortSignal) =>
      get(pageOf(isAudit), "/audit", { ...query(conditions), cursor }, signal),
    auditSummary: (conditions: Conditions, signal: AbortSignal) =>
      get(isAuditSummary, "/audit/summary", query(conditions), signal),
    calls: (period: Period, cursor: string | null, signal: AbortSignal) =>
      get(pageOf(isCall), "/llm-calls", { ...range(period), cursor }, signal, keepAmounts),
    usage: (period: Period, signal: AbortSignal) => get(isUsage, "/llm-usage", range(period), signal, keepAmounts),
  };
}

export type MonitoringApi = ReturnType<typeof createMonitoringApi>;
