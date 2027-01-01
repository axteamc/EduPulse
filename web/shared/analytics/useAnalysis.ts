import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router";
import { ApiError } from "../../shared/http/errors.ts";
import { isUuid } from "../../shared/http/shape.ts";
import { type Load, useLoad } from "../../shared/http/useLoad.ts";
import type { AnalyticsApi, Batch, Week } from "./api.ts";
import { completeWeeks } from "../../shared/weeks.ts";

/** 화면이 조회할 성공 배치와 고를 수 있는 주(최근 순). */
export interface Basis {
  /** 기간은 배치를 직접 읽을 수 있을 때만 안다. */
  batch: { id: string; source: Batch["source"] | undefined; span: { from: string; until: string } | null };
  weeks: string[];
  /** 주를 고를 수 없다. 주소에 다른 주가 있으면 그대로 요청해 서버가 판정한다. */
  fixed: boolean;
}

/** 배정 강의만 있는 교육자의 기준. 배치 목록은 403이라 홈이 준 배치와 주를 쓴다. */
async function fromHome(api: AnalyticsApi, batchId: string | null, signal: AbortSignal): Promise<Basis | null> {
  const home = await api.home(signal);
  const id = batchId ?? home.batchId;
  if (id === null) return null;
  const known = id === home.batchId && home.weekStart !== null;
  return { batch: { id, span: null, source: id === home.batchId ? home.source : undefined }, weeks: known ? [home.weekStart ?? ""] : [], fixed: true };
}

/** batchId가 없으면 가장 최근에 접수된 성공 배치. 성공 배치가 하나도 없으면 null이다. */
export async function loadBasis(
  api: AnalyticsApi,
  batchId: string | null,
  signal: AbortSignal,
): Promise<Basis | null> {
  // 주소에서 온 값이라 배치 ID 모양이 아니면 없는 배치로 본다.
  if (batchId !== null && !isUuid(batchId)) throw new ApiError(404, "NOT_FOUND");
  if (!api.whole) return fromHome(api, batchId, signal);
  const batch = batchId === null ? await api.latestSuccess(signal) : await api.batch(batchId, signal);
  if (batch === null) return null;
  if (batch.state !== "SUCCEEDED") throw new ApiError(422, "BATCH_NOT_READY");
  const { id, from, until } = batch;
  return { batch: { id, source: batch.source, span: { from, until } }, weeks: completeWeeks(from, until, Date.now()), fixed: false };
}

/** 주소의 batchId·weekStart와 필터. 선택은 모두 주소에 두어 뒤로가기로 돌아갈 수 있다. */
export function useAnalysis(api: AnalyticsApi) {
  const [params, setParams] = useSearchParams();
  const batchId = params.get("batchId");
  const load = useCallback<Load<Basis | null>>((signal) => loadBasis(api, batchId, signal), [api, batchId]);
  const { state, reload } = useLoad(load);

  const basis = state.status === "ok" ? state.data : null;
  const weekStart = params.get("weekStart") ?? basis?.weeks[0] ?? null;
  const batch = basis?.batch ?? null;
  const usable = weekStart !== null && basis !== null && (basis.fixed || basis.weeks.includes(weekStart));
  const ready = usable ? batch : null;
  const week = useMemo<Week | null>(
    () => (ready === null || weekStart === null ? null : { batchId: ready.id, weekStart }),
    [ready, weekStart],
  );

  function select(changes: Record<string, string | null>) {
    const next = new URLSearchParams(params);
    for (const [name, value] of Object.entries(changes)) {
      if (value === null) next.delete(name);
      else next.set(name, value);
    }
    setParams(next);
  }

  /** 지금 보는 배치와 주를 이어받는 다른 분석 화면의 주소. 그 사이 새 배치가 끝나도 같은 자료를 연다. */
  function linkTo(path: string): string {
    const next = new URLSearchParams();
    if (batch !== null) next.set("batchId", batch.id);
    if (week !== null) next.set("weekStart", week.weekStart);
    return next.size > 0 ? `${path}?${next}` : path;
  }

  return { state, reload, params, batch, weeks: basis?.weeks ?? [], week, select, linkTo, whole: api.whole };
}

export type Analysis = ReturnType<typeof useAnalysis>;
