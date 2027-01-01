import { useCallback } from "react";
import { Link } from "react-router";
import { type Load, useLoad } from "../../shared/http/useLoad.ts";
import { LoadFailure, LoadingLine } from "../../shared/ui/LoadFailure.tsx";
import { ScreenTitle } from "../../shared/ui/ScreenTitle.tsx";
import type { AnalyticsApi, Summary, Week } from "../../shared/analytics/api.ts";
import { BasisNotice } from "../../shared/analytics/BasisNotice.tsx";
import { CourseMetrics } from "../../shared/analytics/CourseMetrics.tsx";
import { count, decimal, weekFullRange, weekRange } from "../../shared/format.ts";
import type { Home } from "../../shared/analytics/home.ts";
import { sourceName } from "../../shared/analytics/lessons.ts";
import { Band, Caption, HeroFigure, pairGrid, quadGrid, ShortWindowNote, Tile } from "../../shared/ui/parts.tsx";
import { useAnalysis } from "../../shared/analytics/useAnalysis.ts";
import { WeekFilter } from "../../shared/ui/WeekFilter.tsx";
import { addDays } from "../../shared/weeks.ts";
import type { Role } from "../auth/session.ts";
import { seoulDate } from "../monitoring/period.ts";

const RECENT_DAYS = 7;

interface Sentence {
  text: string;
  /** 다음 행동. 갈 곳이 없으면 null이다. */
  next: { to: string; action: string } | null;
}

/** 한 주의 마지막 날이 오늘에서 7일을 넘었으면 이번 주라고 부르지 않는다. */
function weekName(weekStart: string | null): string {
  if (weekStart === null) return "이번 주";
  const recent = addDays(weekStart, 6 + RECENT_DAYS) >= seoulDate(new Date());
  return recent ? "이번 주" : `${weekRange(weekStart)} 주간`;
}

/** 상태마다 고정한 첫 문장(D2.2 §1). 강의 이름은 선별된 차시가 있을 때만 쓴다. */
function stateSentence({ state, selected, batchId, weekStart }: Home, lead: boolean): Sentence {
  const query = (more: Record<string, string> = {}) =>
    new URLSearchParams({ ...(batchId && { batchId }), ...(weekStart && { weekStart }), ...more }).toString();
  const courses = { to: `/courses?${query()}`, action: "강의별로 보기" };
  const [first, ...rest] = selected;
  if (state === "SELECTED" && first !== undefined) {
    const more = rest.length > 0 ? ` · 외 ${rest.length}개 차시` : "";
    return {
      text: `${first.courseTitle} ${first.position}차시${more}`,
      next: { to: `/courses?${query({ courseId: first.courseId, lessonId: first.lessonId })}`, action: "이 차시 보기" },
    };
  }
  switch (state) {
    case "SMALL_SAMPLE":
      return { text: "학습한 사람이 적어 차시를 비교하지 않았어요", next: courses };
    case "SHORT_OBSERVATION":
      return { text: "자료 기간이 짧아 차시를 비교하지 않았어요", next: courses };
    case "NO_LESSON_INFO":
      return { text: "차시별 자료가 없어 비교하지 않았어요", next: courses };
    case "NO_DATA":
      return {
        text: "아직 볼 수 있는 학습 기록이 없어요",
        next: lead ? { to: "/settings/imports", action: "받아온 자료 보기" } : null,
      };
    default:
      return {
        text: `${weekName(weekStart)}에 따로 확인할 차시는 없어요`,
        next: { to: `/reports?${query()}`, action: "보고서 보기" },
      };
  }
}

function Plain({ sentence: { text, next } }: { sentence: Sentence }) {
  return (
    <div className="flex flex-col items-start gap-1.5">
      <p className="font-kr text-band leading-read font-light tracking-krb [overflow-wrap:anywhere]">{text}</p>
      {next && (
        <Link to={next.to} className="text-link">
          {next.action}
        </Link>
      )}
    </div>
  );
}

function First({ home, role, lead }: { home: Home; role: Role; lead: boolean }) {
  const { pendingApprovals, state, batchId, weekStart, source } = home;
  const sentence = stateSentence(home, lead);
  const pending = role === "APPROVER" && pendingApprovals > 0;
  return (
    <>
      <div data-testid="first">
        {pending ? (
          <Band label="승인할 보고서" to="/reports/approvals" action="승인하러 가기">
            {`승인을 기다리는 보고서가 ${count(pendingApprovals)}건 있어요`}
          </Band>
        ) : state === "SELECTED" && sentence.next ? (
          <Band label="먼저 확인할 차시" to={sentence.next.to} action={sentence.next.action}>
            {sentence.text}
          </Band>
        ) : (
          <Plain sentence={sentence} />
        )}
      </div>
      {pending && (
        <div className="mt-5">
          <Plain sentence={sentence} />
        </div>
      )}
      {batchId && (
        <p data-testid="source" className="mt-3 text-meta text-text-2">
          {[weekStart ? weekFullRange(weekStart) : null, sourceName(source)]
            .filter(Boolean)
            .join(" · ")}
        </p>
      )}
    </>
  );
}

/** 주와 상관없이 남은 일로 가는 길. 건수를 주는 API가 없어 숫자는 쓰지 않는다. */
function Remaining({ role }: { role: Role }) {
  const [status, label] =
    role === "APPROVER" ? ["APPROVED", "승인했지만 아직 보내지 않은 보고서"] : ["REJECTED", "수정 요청 보고서"];
  return (
    <Link to={`/reports?status=${status}`} className="act mt-10 h-auto! min-h-12 flex-wrap py-2">
      <span>다른 주에 남은 일</span>
      <span>{label} 보기 →</span>
    </Link>
  );
}

function Totals({ summary: { metrics } }: { summary: Summary }) {
  return (
    <div className={pairGrid}>
      <Tile label="이번 주 학습자" value={count(metrics.active)} unit="명" note="로그인했거나 강의를 연 사람" />
      <Tile label="전체 학습자" value={count(metrics.observed)} unit="명" note="한 번 이상 학습한 사람" />
      <Tile
        label="한 번에 공부한 시간"
        value={metrics.meanMinutes === null ? null : decimal(metrics.meanMinutes)}
        unit="분"
        note={`학습 ${count(metrics.sessions)}번의 평균`}
      />
      <Tile
        label="평균 진도율"
        value={metrics.meanProgress === null ? null : decimal(metrics.meanProgress)}
        unit="%"
        note={`수강 ${count(metrics.progressPairs)}건 기준`}
      />
    </div>
  );
}

function Gaps({ summary: { metrics, shortWindow } }: { summary: Summary }) {
  const normal = metrics.observed - metrics.watch - metrics.high;
  return (
    <>
      <Caption aside={<p>마지막 학습일 기준</p>}>학습 상태</Caption>
      <div className={quadGrid}>
        <Tile wide tone="pale" label="꾸준히 학습 중" value={count(normal)} unit="명" note="쉰 지 6일 이하" />
        <Tile wide label="일주일 넘게 쉼" value={count(metrics.watch)} unit="명" note="쉰 지 7~13일" />
        <Tile wide tone={metrics.high > 0 ? "accent" : undefined} label="2주 넘게 쉼" value={count(metrics.high)} unit="명" note="쉰 지 14일 이상" />
        <Tile
          wide
          tone="pale"
          label="진도가 멈춤"
          value={shortWindow ? null : count(metrics.stalled)}
          unit="명"
          none="아직 알 수 없어요"
          note="2주간 진도 변화 없이 30% 미만"
        />
      </div>
      {shortWindow && <ShortWindowNote />}
    </>
  );
}

/** 기관 전체의 한 주. */
function Weekly({ api, week }: { api: AnalyticsApi; week: Week }) {
  const load = useCallback<Load<Summary>>((signal) => api.weekly(week, null, signal), [api, week]);
  const { state, reload } = useLoad(load);
  if (state.status === "loading") return <LoadingLine />;
  if (state.status === "failed") return <LoadFailure error={state.error} onRetry={reload} />;
  const { metrics } = state.data;
  return (
    <>
      <div className="grid gap-6 nav:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)] nav:items-end">
        <div className="hero-left min-w-0">
          <h2 className="font-kr text-h3 font-medium tracking-krt">학습 참여율</h2>
          <HeroFigure figure={{ value: metrics.activeRate === null ? null : decimal(metrics.activeRate), unit: "%" }} />
          <p className="mt-3 text-meta text-text-2">
            {`전체 ${count(metrics.observed)}명 중 ${count(metrics.active)}명 참여`}
          </p>
        </div>
        <Totals summary={state.data} />
      </div>
      <Gaps summary={state.data} />
    </>
  );
}

export function HomePage({ api, role }: { api: AnalyticsApi; role: Role }) {
  const analysis = useAnalysis(api);
  const { state: basis, weeks, week, select } = analysis;
  const load = useCallback<Load<Home>>((signal) => api.home(signal), [api]);
  const { state, reload } = useLoad(load);
  // 배치가 하나도 없으면 첫 문장이 이미 알린다.
  const empty = basis.status === "ok" && basis.data === null;
  return (
    <>
      <div className="sr-only">
        <ScreenTitle name="홈" heading="오늘 확인할 것" />
      </div>
      {state.status === "loading" && <LoadingLine />}
      {state.status === "failed" && <LoadFailure error={state.error} onRetry={reload} />}
      {state.status === "ok" && <First home={state.data} role={role} lead={role === "REQUESTER" && api.whole} />}
      {!empty && (
        <>
          <Caption
            aside={
              api.whole ? (
                <WeekFilter
                  weeks={weeks}
                  value={week?.weekStart ?? null}
                  onSelect={(weekStart) => {
                    select({ weekStart });
                  }}
                />
              ) : (
                week && <p>{weekFullRange(week.weekStart)}</p>
              )
            }
          >
            한 주 학습 현황
          </Caption>
          <BasisNotice analysis={analysis} role={role} weekly />
          {week && (api.whole ? <Weekly api={api} week={week} /> : <CourseMetrics api={api} week={week} />)}
        </>
      )}
      <Remaining role={role} />
    </>
  );
}
