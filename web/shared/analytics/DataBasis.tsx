import { useCallback } from "react";
import { type Load, useLoad } from "../../shared/http/useLoad.ts";
import type { AnalyticsApi } from "./api.ts";
import { count, period } from "../../shared/format.ts";
import { type Basis, loadBasis } from "./useAnalysis.ts";

/** 메뉴 아래의 자료 기준(DESIGN §6.9). 실패는 화면 본문이 알리므로 여기서는 비워 둔다. */
export function DataBasis({ api, batchId }: { api: AnalyticsApi; batchId: string | null }) {
  const loadBatch = useCallback<Load<Basis | null>>((signal) => loadBasis(api, batchId, signal), [api, batchId]);
  const { state } = useLoad(loadBatch);
  const basis = state.status === "ok" ? state.data : null;
  const id = basis?.batch.id;
  const weekStart = basis?.weeks[0];
  const loadObserved = useCallback<Load<number>>(
    async (signal) => {
      if (id === undefined || weekStart === undefined) throw new Error("배치나 주가 없다");
      const { metrics } = await api.weekly({ batchId: id, weekStart }, null, signal);
      return metrics.observed;
    },
    [api, id, weekStart],
  );
  const observed = useLoad(id === undefined || weekStart === undefined || !api.whole ? null : loadObserved).state;
  if (basis === null) return null;
  return (
    <p data-testid="basis" className="hidden border-t border-line px-2 pt-3 text-label text-text-2 nav:block">
      지금 보는 학습 자료
      <br />
      {basis.batch.span && period(basis.batch.span.from, basis.batch.span.until)}
      {observed.status === "ok" && ` · 학습자 ${count(observed.data)}명`}
    </p>
  );
}
