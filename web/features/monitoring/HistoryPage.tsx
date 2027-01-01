import { useCallback, useMemo } from "react";
import { Link } from "react-router";
import { type Load, useLoad } from "../../shared/http/useLoad.ts";
import { type LoadPage, usePages } from "../../shared/http/usePages.ts";
import { LoadFailure, LoadingLine } from "../../shared/ui/LoadFailure.tsx";
import { MoreRows } from "../../shared/ui/MoreRows.tsx";
import { ScrollX } from "../../shared/ui/ScrollX.tsx";
import { count, moment } from "../../shared/format.ts";
import { Band, Caption, Hero, pairGrid, Tile } from "../../shared/ui/parts.tsx";
import type { Role } from "../auth/session.ts";
import { STATUS_NAMES } from "../../shared/reports/format.ts";
import { withReport } from "../../shared/reports/routes.ts";
import { actionName } from "./actions.ts";
import type { Audit, AuditSummary, MonitoringApi } from "./api.ts";
import { ConditionForm } from "./ConditionForm.tsx";
import { type Conditions, conditionProblem, useConditions } from "./period.ts";
import { useRestored } from "./useRestored.ts";

const statusName = (status: string) => new Map<string, string>(Object.entries(STATUS_NAMES)).get(status) ?? status;
const reportLink = (reportId: string) => withReport("/reports", new URLSearchParams(), reportId);

function AuditRow({ audit }: { audit: Audit }) {
  const { beforeStatus: before, afterStatus: after } = audit;
  return (
    <tr>
      <td className="whitespace-nowrap text-text-2">{moment(audit.recordedAt)}</td>
      <td className="key">
        <Link to={reportLink(audit.reportId)} className="text-link whitespace-nowrap">
          보고서 열기
        </Link>
      </td>
      <td>
        <span className={audit.actorId === null ? "tag" : "tag line"}>
          {audit.actorId === null ? "자동" : "사람"}
        </span>
      </td>
      <td className="py-1.5">
        <span className={audit.action === "UNKNOWN" ? "tag accent" : "font-medium"}>{actionName(audit.action)}</span>
        <span className="block text-label text-text-2">{before === null || before === after ? statusName(after) : `${statusName(before)} → ${statusName(after)}`}</span>
      </td>
      <td className="py-1.5">
        {audit.reason}
      </td>
    </tr>
  );
}

function Totals({ total }: { total: AuditSummary }) {
  return (
    <div className={pairGrid}>
      <Tile label="보낸 보고서" value={count(total.accepted)} unit="건" note="이메일이나 슬랙으로 보냈어요" />
      <Tile
        label="도착 확인 필요"
        tone={total.unresolved > 0 ? "accent" : undefined}
        value={count(total.unresolved)}
        unit="건"
        note="도착했는지 아직 모르는 보고서"
      />
      <Tile label="수정 요청" tone="pale" value={count(total.rejected)} unit="건" note="이유는 아래 기록에 있어요" />
      <Tile
        label="다시 보낸 횟수"
        tone="pale"
        value={count(total.retried)}
        unit="건"
        note={`세 번 모두 실패 ${count(total.exhausted)}건`}
      />
    </div>
  );
}

export function HistoryPage({ api, role }: { api: MonitoringApi; role: Role }) {
  const { from, until, reportId, apply } = useConditions();
  const conditions = useMemo<Conditions>(() => ({ from, until, reportId }), [from, until, reportId]);
  const usable = conditionProblem(conditions) === null;
  const loadTotal = useCallback<Load<AuditSummary>>((signal) => api.auditSummary(conditions, signal), [api, conditions]);
  const loadRows = useCallback<LoadPage<Audit>>(
    (cursor, signal) => api.audit(conditions, cursor, signal),
    [api, conditions],
  );
  const { state, reload: reloadTotal } = useLoad(usable ? loadTotal : null);
  const rows = usePages(usable ? loadRows : null);
  const { reload: reloadRows } = rows;
  const reload = useCallback(() => {
    reloadTotal();
    reloadRows();
  }, [reloadTotal, reloadRows]);
  useRestored(reload);

  const total = state.status === "ok" ? state.data : null;
  const waiting = total?.unresolvedReportId ?? null;
  return (
    <>
      <Hero
        name="지난 기록"
        lead="보고서를 쓰고, 승인하고, 보낸 일이 모두 남아요"
        figure={total ? { value: count(total.records), unit: "건" } : undefined}
        note={total && (reportId === "" ? "모든 보고서의 기록이에요" : "보고서 하나의 기록만 보고 있어요")}
      >
        {total && <Totals total={total} />}
      </Hero>
      {usable && state.status === "loading" && <LoadingLine />}
      {state.status === "failed" && <LoadFailure error={state.error} onRetry={reloadTotal} />}
      {role === "ADMIN" && waiting !== null && (
        <Band label="도착 확인" to={reportLink(waiting)} action="확인하러 가기">
          보고서가 도착했는지 알 수 없어요. 이메일이나 슬랙의 보낸 기록을 확인해 주세요.
        </Band>
      )}
      <ConditionForm
        applied={conditions}
        onApply={(next) => {
          if (next.from === from && next.until === until && next.reportId === reportId) reload();
          else apply(next);
        }}
      />
      {usable && (
        <section aria-label="기록">
          <Caption aside={<p>시각은 한국 시간</p>}>기록</Caption>
          {rows.status === "loading" && <LoadingLine />}
          {rows.status === "failed" && <LoadFailure error={rows.error} onRetry={reloadRows} />}
          {rows.status === "ok" && rows.items.length === 0 && (
            <p className="text-lead text-text-2">조건에 맞는 기록이 없어요.</p>
          )}
          {rows.items.length > 0 && (
            <>
              <ScrollX>
                <table className="table">
                  <thead>
                    <tr>
                      <th scope="col">언제</th>
                      <th scope="col">보고서</th>
                      <th scope="col">누가</th>
                      <th scope="col">무엇을</th>
                      <th scope="col">이유</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.items.map((audit) => (
                      <AuditRow key={`${audit.reportId}:${audit.version}`} audit={audit} />
                    ))}
                  </tbody>
                </table>
              </ScrollX>
              <MoreRows pages={rows} unit="건" />
            </>
          )}
        </section>
      )}
    </>
  );
}
