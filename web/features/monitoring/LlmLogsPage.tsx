import { Fragment, useCallback, useId, useMemo, useState } from "react";
import { type Load, useLoad } from "../../shared/http/useLoad.ts";
import { type LoadPage, usePages } from "../../shared/http/usePages.ts";
import { LoadFailure, LoadingLine } from "../../shared/ui/LoadFailure.tsx";
import { MoreRows } from "../../shared/ui/MoreRows.tsx";
import { ScrollX } from "../../shared/ui/ScrollX.tsx";
import { count, decimal, moment } from "../../shared/format.ts";
import { Caption, type Figure, Hero, pairGrid, Tile } from "../../shared/ui/parts.tsx";
import type { Call, MonitoringApi, Usage } from "./api.ts";
import { ConditionForm } from "./ConditionForm.tsx";
import { cents } from "./cost.ts";
import { usd } from "./model.mjs";
import { type Conditions, conditionProblem, useConditions } from "./period.ts";
import { useRestored } from "./useRestored.ts";

function costFigure({ calls, knownCostUsd, unknownCostCount }: Usage): Figure {
  if (calls === 0) return { value: null, unit: "USD", none: "사용 기록 없음" };
  // 단가를 하나도 모르면 0달러가 아니다.
  if (calls === unknownCostCount) return { value: null, unit: "USD", none: "금액을 알 수 없음" };
  return { value: cents(knownCostUsd), unit: "USD" };
}

function costNote({ calls, knownCostUsd, unknownCostCount }: Usage): string {
  const missing = unknownCostCount === 0 ? "" : `가격을 몰라서 빠진 사용이 ${count(unknownCostCount)}건 있어요`;
  if (calls === unknownCostCount) return missing;
  return [`정확한 금액 ${usd(knownCostUsd)}`, ...(missing === "" ? [] : [missing])].join(" · ");
}

const RESULTS = new Map([
  ["MODEL_TIMEOUT", "시간 초과"],
  ["MODEL_INVALID", "기준에 안 맞는 글"],
  ["MODEL_ERROR", "연결 실패"],
]);

const tokens = (value: number | null) => (value === null ? "—" : count(value));

function CallRow({ call }: { call: Call }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const ok = call.result === "OK";
  return (
    <Fragment>
      <tr>
        <td className="whitespace-nowrap text-text-2">{moment(call.startedAt)}</td>
        <td>{call.model}</td>
        <td className="num text-lead">{`${tokens(call.tokensIn)} / ${tokens(call.tokensOut)}`}</td>
        <td className="num text-lead">{call.latencyMs === null ? "—" : `${decimal(call.latencyMs / 1000)}초`}</td>
        <td>
          <span className={ok ? "tag" : "tag accent"}>{ok ? "성공" : (RESULTS.get(call.errorCode ?? "") ?? "실패")}</span>
        </td>
        <td className={call.costUsd === null ? "num none" : "num text-lead"}>
          {call.costUsd === null ? "알 수 없음" : usd(call.costUsd)}
        </td>
        <td className="text-right">
          <button
            type="button"
            className="btn whitespace-nowrap"
            aria-expanded={open}
            aria-controls={open ? id : undefined}
            onClick={() => {
              setOpen(!open);
            }}
          >
             {open ? "닫기" : "내용 보기"}
          </button>
        </td>
      </tr>
      {open && (
        <tr id={id}>
          <td colSpan={7} className="max-w-none! bg-tile py-2.5! text-meta">
            <dl className="row-detail grid gap-1.5">
              <div>
                <dt className="font-medium">AI에게 준 내용</dt>
                <dd className="text-text-2">{call.safeInput}</dd>
              </div>
              <div>
                <dt className="font-medium">AI가 쓴 내용</dt>
                <dd className="text-text-2">{call.safeOutput ?? "쓴 내용이 없어요"}</dd>
              </div>
            </dl>
          </td>
        </tr>
      )}
    </Fragment>
  );
}

/** 모델 호출의 비용과 결과(M 전용). 원문 대신 서버가 가린 요약만 받는다. */
export function LlmLogsPage({ api }: { api: MonitoringApi }) {
  const { from, until, apply } = useConditions();
  const conditions = useMemo<Conditions>(() => ({ from, until, reportId: "" }), [from, until]);
  const usable = conditionProblem(conditions) === null;
  const loadUsage = useCallback<Load<Usage>>((signal) => api.usage(conditions, signal), [api, conditions]);
  const loadCalls = useCallback<LoadPage<Call>>(
    (cursor, signal) => api.calls(conditions, cursor, signal),
    [api, conditions],
  );
  const { state, reload: reloadUsage } = useLoad(usable ? loadUsage : null);
  const calls = usePages(usable ? loadCalls : null);
  const { reload: reloadCalls } = calls;
  const reload = useCallback(() => {
    reloadUsage();
    reloadCalls();
  }, [reloadUsage, reloadCalls]);
  useRestored(reload);

  const usage = state.status === "ok" ? state.data : null;
  return (
    <>
      <Hero
        name="AI 사용 기록"
        lead="보고서 초안을 쓰는 데 든 AI 비용이에요. 단위는 미국 달러예요."
        figure={usage ? costFigure(usage) : undefined}
        note={usage && costNote(usage)}
      >
        {usage && (
          <div className={pairGrid}>
            <Tile label="AI 사용 횟수" value={count(usage.calls)} unit="회" note="실패한 것도 세었어요" />
            <Tile
              label="금액을 모르는 사용"
              tone={usage.unknownCostCount > 0 ? "accent" : undefined}
              value={count(usage.unknownCostCount)}
              unit="건"
              note="가격이 등록되지 않았어요"
            />
          </div>
        )}
      </Hero>
      {usable && state.status === "loading" && <LoadingLine />}
      {state.status === "failed" && <LoadFailure error={state.error} onRetry={reloadUsage} />}
      <ConditionForm
        applied={conditions}
        onApply={(next) => {
          if (next.from === from && next.until === until) reload();
          else apply(next);
        }}
      />
      {usable && (
        <section aria-label="사용 내역">
          <Caption aside={<p>시각은 한국 시간</p>}>사용 내역</Caption>
          {calls.status === "loading" && <LoadingLine />}
          {calls.status === "failed" && <LoadFailure error={calls.error} onRetry={reloadCalls} />}
          {calls.status === "ok" && calls.items.length === 0 && (
            <p className="text-lead text-text-2">이 기간에 사용한 기록이 없어요.</p>
          )}
          {calls.items.length > 0 && (
            <>
              <ScrollX>
                <table className="table">
                  <thead>
                    <tr>
                      <th scope="col">언제</th>
                      <th scope="col">사용한 AI</th>
                      <th scope="col" className="num">읽은 양 / 쓴 양</th>
                      <th scope="col" className="num">걸린 시간</th>
                      <th scope="col">결과</th>
                      <th scope="col" className="num">비용</th>
                      <th scope="col" className="num">내용</th>
                    </tr>
                  </thead>
                  <tbody>
                    {calls.items.map((call) => (
                      <CallRow key={call.id} call={call} />
                    ))}
                  </tbody>
                </table>
              </ScrollX>
              <MoreRows pages={calls} unit="건" />
            </>
          )}
        </section>
      )}
    </>
  );
}
