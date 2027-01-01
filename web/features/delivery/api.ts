/** 발송 API(OpenAPI send·delivery·retry·reconcile). */

import type { Request } from "../../shared/http/client.ts";
import { createOrgApi } from "../../shared/http/orgApi.ts";
import { isBoolean, isNumber, isText, listOf, nullable, oneOf, type Shape, shape } from "../../shared/http/shape.ts";
import { isChange, isStatus } from "../../shared/reports/api.ts";

const isAttempt = shape({
  attemptNo: isNumber,
  startedAt: isText,
  endedAt: nullable(isText),
  outcome: oneOf("SENDING", "ACCEPTED", "FAILED", "UNKNOWN"),
  errorCode: nullable(isText),
});
const isDelivery = shape({
  id: isText,
  state: oneOf("QUEUED", "SENDING", "ACCEPTED", "FAILED", "UNKNOWN"),
  acceptedAt: nullable(isText),
  attempts: listOf(isAttempt),
  /** 접수했으면 연습으로 접수했는지, 그 밖에는 지금 보내면 연습인지. */
  practice: isBoolean,
});
const isQueued = shape({ reportId: isText, version: isNumber, status: isStatus, deliveryId: isText });

export type Attempt = Shape<typeof isAttempt>;
export type Delivery = Shape<typeof isDelivery>;
/** 관리자가 제공자 이력에서 확인한 결과. */
export type Verdict = "ACCEPTED" | "FAILED";

export function createDeliveryApi(request: Request, orgId: string) {
  const { get, write } = createOrgApi(request, orgId);
  return {
    delivery: (id: string, signal: AbortSignal) => get(isDelivery, `/deliveries/${id}`, {}, signal),
    send: (reportId: string, version: number, key: string, signal: AbortSignal) =>
      write(isQueued, "POST", `/reports/${reportId}/send`, { version }, key, signal),
    retry: (id: string, version: number, key: string, signal: AbortSignal) =>
      write(isQueued, "POST", `/deliveries/${id}/retry`, { version }, key, signal),
    reconcile: (id: string, version: number, outcome: Verdict, evidenceRef: string, key: string, signal: AbortSignal) =>
      write(isChange, "POST", `/deliveries/${id}/reconcile`, { version, outcome, evidenceRef }, key, signal),
  };
}

export type DeliveryApi = ReturnType<typeof createDeliveryApi>;
