import { useCallback, useMemo } from "react";
import { Link } from "react-router";
import type { LoadPage } from "../../shared/http/usePages.ts";
import { LoadFailure } from "../../shared/ui/LoadFailure.tsx";
import { moment } from "../../shared/format.ts";
import type { Report } from "../../shared/reports/api.ts";
import { useLatest } from "../../shared/http/useLatest.ts";
import { actionName } from "./actions.ts";
import type { Audit, MonitoringApi } from "./api.ts";
import { daysUntil, historyLink, MAX_DAYS, seoulDate } from "./period.ts";

/** 리포트 상세의 감사 이력. API가 한 번에 받는 90일을 마지막 변경일부터 거꾸로 조회한다. */
export function ReportHistory({ api, report }: { api: MonitoringApi; report: Report }) {
  const { reportId, version, updatedAt } = report;
  const period = useMemo(() => daysUntil(seoulDate(new Date(updatedAt)), MAX_DAYS), [updatedAt]);
  const loadPage = useCallback<LoadPage<Audit>>(
    (cursor, signal) => api.audit({ ...period, reportId }, cursor, signal),
    [api, period, reportId],
  );
  const load = useCallback(
    async (signal: AbortSignal) => ({ version, page: await loadPage(null, signal) }),
    [loadPage, version],
  );
  const { data, state, reload } = useLatest(load);
  return (
    <section aria-label="이 보고서의 기록" className="border-t border-line pt-2.5 text-meta">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-ui font-medium">이 보고서의 기록</h2>
        <Link to={historyLink(period, reportId)} className="text-link">
          모두 보기
        </Link>
      </div>
      {data === null && state.status === "loading" && <p className="text-text-2">불러오는 중이에요.</p>}
      {state.status === "failed" && <LoadFailure error={state.error} onRetry={reload} />}
      {data?.page.items.length === 0 && <p className="text-text-2">이 기간에 남은 기록이 없어요.</p>}
      {data !== null && data.page.items.length > 0 && (
        <ol>
          {data.page.items.map((audit) => (
            <li key={audit.version} className="border-b border-line py-1.5">
              <span className="flex justify-between gap-3">
                <span>{actionName(audit.action)}</span>
                <span className="text-text-2">{moment(audit.recordedAt)}</span>
              </span>
              {audit.reason !== null && <span className="block text-text-2">{audit.reason}</span>}
            </li>
          ))}
        </ol>
      )}
      {data !== null && data.page.nextCursor !== null && (
        <p className="pt-1.5 text-text-2">{`최근 ${data.page.items.length}건만 보여요.`}</p>
      )}
    </section>
  );
}
