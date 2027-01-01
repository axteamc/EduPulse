/** 적재·분석 API(OpenAPI batches·quality·issues·weekly·courses·risks). 응답 모양을 확인해 돌려준다. */

import type { Request } from "../../shared/http/client.ts";
import { readJson } from "../../shared/http/errors.ts";
import {
  type Guard,
  isBoolean,
  isNumber,
  isText,
  nullable,
  oneOf,
  type Page,
  pageOf,
  type Shape,
  shape,
} from "../../shared/http/shape.ts";

import { isHome } from "./home.ts";
import { isLessonReport, isSource } from "./lessons.ts";

export const BATCH_STATES = ["QUEUED", "RUNNING", "SUCCEEDED", "FAILED"] as const;
export const BANDS = ["HIGH", "WATCH", "NORMAL"] as const;
export const UNITS = ["PERCENT", "FRACTION"] as const;
export type BatchState = (typeof BATCH_STATES)[number];
export type Band = (typeof BANDS)[number];
export type Unit = (typeof UNITS)[number];

const isBatch = shape({
  id: isText,
  state: oneOf(...BATCH_STATES),
  errorCode: nullable(isText),
  createdAt: isText,
  from: isText,
  until: isText,
  unit: oneOf(...UNITS),
  source: isSource,
});
export const isMetrics = shape({
  observed: isNumber,
  active: isNumber,
  activeRate: nullable(isNumber),
  sessions: isNumber,
  meanMinutes: nullable(isNumber),
  progressPairs: isNumber,
  meanProgress: nullable(isNumber),
  watch: isNumber,
  high: isNumber,
  stalled: isNumber,
  riskTotal: isNumber,
});
const isSummary = shape({ metrics: isMetrics, shortWindow: isBoolean });
const isCourse = shape({ courseId: isText, metrics: isMetrics });
export const isRisk = shape({
  userId: isText,
  lastActive: isText,
  gapDays: isNumber,
  band: oneOf(...BANDS),
  stalled: nullable(isBoolean),
});
export type Batch = Shape<typeof isBatch>;
export type Metrics = Shape<typeof isMetrics>;
export type Summary = Shape<typeof isSummary>;
export type Course = Shape<typeof isCourse>;
export interface Week {
  batchId: string;
  weekStart: string;
}

type Query = Record<string, string | null>;

/** whole은 기관 전체를 볼 수 있는지. 배정 강의만 있는 교육자는 배치 목록 대신 홈에서 자료 기준을 받는다. */
export function createAnalyticsApi(request: Request, orgId: string, whole: boolean) {
  const base = `/api/v1/orgs/${encodeURIComponent(orgId)}`;

  async function get<T>(guard: Guard<T>, path: string, query: Query, signal: AbortSignal): Promise<T> {
    const given = Object.entries(query).filter((entry): entry is [string, string] => entry[1] !== null);
    const search = new URLSearchParams(given).toString();
    const response = await request(`${base}${path}${search && "?"}${search}`, { signal });
    return readJson(response, (body) => (guard(body) ? body : null));
  }
  const list = <T>(guard: Guard<T>, path: string, query: Query, signal: AbortSignal): Promise<Page<T>> =>
    get(pageOf(guard), path, query, signal);
  const batchPath = (id: string) => `/batches/${encodeURIComponent(id)}`;

  return {
    whole,
    home: (signal: AbortSignal) => get(isHome, "/home", {}, signal),
    latestSuccess: async (signal: AbortSignal): Promise<Batch | null> => {
      const page = await list(isBatch, "/batches", { state: "SUCCEEDED", limit: "1" }, signal);
      return page.items[0] ?? null;
    },
    batch: (id: string, signal: AbortSignal) => get(isBatch, batchPath(id), {}, signal),
    weekly: (week: Week, courseId: string | null, signal: AbortSignal) =>
      get(isSummary, "/analytics/weekly", { ...week, courseId }, signal),
    courses: (week: Week, limit: string | null, cursor: string | null, signal: AbortSignal) =>
      list(isCourse, "/analytics/courses", { ...week, limit, cursor }, signal),
    lessons: (week: Week, courseId: string, signal: AbortSignal) =>
      get(isLessonReport, "/analytics/lessons", { ...week, courseId }, signal),
  };
}

export type AnalyticsApi = ReturnType<typeof createAnalyticsApi>;
