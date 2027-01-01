import { useCallback, useState } from "react";
import { Link } from "react-router";
import { useLoad } from "../../shared/http/useLoad.ts";
import { type LoadPage, type Pages, usePages } from "../../shared/http/usePages.ts";
import type { Choice } from "../../shared/ui/Chips.tsx";
import { FilterText } from "../../shared/ui/FilterText.tsx";
import { LoadFailure, LoadingLine } from "../../shared/ui/LoadFailure.tsx";
import { MoreRows } from "../../shared/ui/MoreRows.tsx";
import { ScreenTitle } from "../../shared/ui/ScreenTitle.tsx";
import { ScrollX } from "../../shared/ui/ScrollX.tsx";
import type { AnalyticsApi, Batch, Course, Week } from "../../shared/analytics/api.ts";
import { BasisNotice } from "../../shared/analytics/BasisNotice.tsx";
import { CourseFailure, CourseHeading } from "../../shared/ui/CourseFilter.tsx";
import { count, fullDate } from "../../shared/format.ts";
import { sourceName } from "../../shared/analytics/lessons.ts";
import { Bar, Caption } from "../../shared/ui/parts.tsx";
import { type Analysis, useAnalysis } from "../../shared/analytics/useAnalysis.ts";
import { WeekFilter } from "../../shared/ui/WeekFilter.tsx";
import type { Role } from "../auth/session.ts";
import type { ReportsApi, SupportEvidence, SupportItem } from "../../shared/reports/api.ts";
import { learnerName } from "../../shared/reports/format.ts";
import { excludedText, mergeCourses, TYPE_NAMES } from "../../shared/reports/support.ts";
import { type BulkDrafts, useBulkDrafts } from "./useBulkDrafts.ts";

type Type = SupportEvidence["type"];

const TYPES = ["COURSE_PLAN", "RETURN"] as const;
const TYPE_CHOICES: Choice<Type | null>[] = [
  { value: null, label: "전체" },
  ...TYPES.map((value) => ({ value, label: TYPE_NAMES[value] })),
];
const AVAILABLE_CHOICES: Choice<"all" | null>[] = [
  { value: null, label: "지금 안내할 수 있는 사람" },
  { value: "all", label: "모두 보기" },
];
const LIMIT = 10;
const NOBODY: ReadonlySet<string> = new Set();

interface RowProps {
  item: SupportItem;
  /** 고를 수 없는 역할이면 null이다. */
  choice: { checked: boolean; disabled: boolean; onToggle: () => void } | null;
  draftLink: string;
}

function LearnerRow({ item, choice, draftLink }: RowProps) {
  const { userId, courseId, type, lastActive, gapDays, otherCourseActive, available } = item;
  return (
    <tr>
      {choice && (
        <td className="w-11">
          <label className="inline-flex min-h-7 min-w-7 items-center pointer-coarse:min-h-11 pointer-coarse:min-w-11">
            <input
              type="checkbox"
              className="size-4 accent-accent"
              aria-label={`${learnerName(userId)} 선택`}
              checked={choice.checked}
              disabled={choice.disabled}
              onChange={choice.onToggle}
            />
          </label>
        </td>
      )}
      <td className="key">
        {choice && available ? (
          <Link to={draftLink} className="text-link" aria-label={`${learnerName(userId)} 안내 보고서 쓰기`}>
            {learnerName(userId)}
          </Link>
        ) : (
          learnerName(userId)
        )}
      </td>
      <td>{courseId}</td>
      <td>{type === null ? "—" : <span className="tag">{TYPE_NAMES[type]}</span>}</td>
      <td>{lastActive === null ? "학습 기록 없음" : fullDate(lastActive)}</td>
      <td className="num">{gapDays === null ? "—" : `${count(gapDays)}일`}</td>
      <td>{otherCourseActive ? "있음" : "없음"}</td>
      <td className="font-kr">{available ? "안내할 수 있어요" : excludedText(item)}</td>
    </tr>
  );
}

/** 요청 결과. 접수한 건은 보고서에서 이어서 검토한다. */
function Results({ bulk: { results, running, accepted, retry } }: { bulk: BulkDrafts }) {
  if (results.length === 0) return null;
  return (
    <section aria-label="안내 초안 요청" className="mt-5 rounded-xs border border-line p-3.5">
      <p role="status" data-testid="bulk-progress" className="font-kr text-ui font-medium">
        {`${results.length}명 중 ${accepted}명 요청했어요`}
      </p>
      <ul aria-label="요청 결과" className="mt-1.5">
        {results.map(({ userId, courseId, state, message }) => (
          <li key={userId} className="flex min-h-11 flex-wrap items-center gap-x-3 border-t border-line py-1.5 text-body">
            <span className="font-num">{learnerName(userId)}</span>
            <span className={state === "failed" ? "text-accent" : "text-text-2"}>{message}</span>
            {state === "failed" && (
              <button
                type="button"
                className="btn ml-auto"
                aria-label={`${learnerName(userId)} 다시 시도`}
                disabled={running}
                onClick={() => {
                  retry({ userId, courseId });
                }}
              >
                다시 시도
              </button>
            )}
          </li>
        ))}
      </ul>
      {accepted > 0 && !running && (
        <>
          <p className="mt-2 text-meta text-text-2">
            초안은 한 사람씩 차례로 만들어요. 아직 안 보이면 잠시 뒤 다시 열어 주세요.
          </p>
          <Link to="/reports?listKind=PERSONAL_COACHING&status=DRAFT" className="text-link mt-2">
            만들어진 초안 보기
          </Link>
        </>
      )}
    </section>
  );
}

interface Filters {
  courses: Pages<Course>;
  courseId: string | null;
  type: Type | null;
  all: boolean;
  select: Analysis["select"];
}

interface TableProps {
  filters: Filters;
  pages: Pages<SupportItem>;
  /** 초안을 만들 수 있는 역할만 고른다. */
  chosen: ReadonlySet<string> | null;
  running: boolean;
  onToggle: (userId: string) => void;
  draftLink: (item: SupportItem) => string;
}

function LearnerTable({ filters, pages, chosen, running, onToggle, draftLink }: TableProps) {
  const full = (chosen?.size ?? 0) >= LIMIT;
  return (
    <>
      <ScrollX>
        <table className="table">
          <thead>
            <tr>
              {chosen && (
                <th scope="col" className="w-11">
                  <span className="sr-only">선택</span>
                </th>
              )}
              <th scope="col" className="w-32">학습자</th>
              <th scope="col" className="w-32">
                <CourseHeading
                  courses={filters.courses}
                  value={filters.courseId}
                  onSelect={(courseId) => {
                    filters.select({ courseId });
                  }}
                />
              </th>
              <th scope="col" className="w-44">
                <FilterText
                  label="필요한 안내"
                  idle="필요한 안내"
                  choices={TYPE_CHOICES}
                  value={filters.type}
                  onSelect={(type) => {
                    filters.select({ type });
                  }}
                />
              </th>
              <th scope="col" className="w-36">마지막 학습일</th>
              <th scope="col" className="num w-20">쉰 기간</th>
              <th scope="col" className="w-28">다른 강의 학습</th>
              <th scope="col" className="w-48">안내할 수 있나요?</th>
            </tr>
          </thead>
          <tbody>
            {pages.items.map((item) => {
              const { userId, courseId, available } = item;
              const checked = chosen?.has(userId) ?? false;
              return (
                <LearnerRow
                  key={`${userId}:${courseId}`}
                  item={item}
                  draftLink={draftLink(item)}
                  choice={
                    chosen && {
                      checked: checked && available,
                      disabled: running || !available || (full && !checked),
                      onToggle: () => {
                        onToggle(userId);
                      },
                    }
                  }
                />
              );
            })}
          </tbody>
        </table>
      </ScrollX>
      {pages.items.length > 0 && <MoreRows pages={pages} unit="건" />}
    </>
  );
}

interface ListProps {
  analytics: AnalyticsApi;
  source: Batch["source"] | undefined;
  api: ReportsApi;
  week: Week;
  filters: Filters;
  requester: boolean;
}

/** 표 머리가 필터라 조건이 바뀌어도 표는 그대로 두고, 이전 조건의 선택과 결과만 비운다. */
function Learners({ api, analytics, source, week, filters, requester }: ListProps) {
  const { courseId, type, all, select } = filters;
  const scope = JSON.stringify([week, courseId, type, all]);
  const [picked, setPicked] = useState<{ scope: string; users: ReadonlySet<string> }>({ scope, users: NOBODY });
  const chosen = picked.scope === scope ? picked.users : NOBODY;
  const setChosen = (users: ReadonlySet<string>) => {
    setPicked({ scope, users });
  };
  const load = useCallback<LoadPage<SupportItem>>(
    (cursor, signal) => api.support(week, { courseId, type, available: all ? null : "true" }, cursor, signal),
    [api, week, courseId, type, all],
  );
  const pages = usePages(load);
  // 배정 교육자의 과거 배치는 목록에 나온 강의에서 같은 배치의 출처를 확인한다.
  const firstCourse = pages.items[0]?.courseId;
  const readSource = useCallback(
    async (signal: AbortSignal) => {
      if (firstCourse === undefined) throw new Error("강의를 고르지 않았다");
      return (await analytics.lessons(week, firstCourse, signal)).source;
    },
    [analytics, firstCourse, week],
  );
  const fallback = useLoad(source === undefined && firstCourse ? readSource : null);
  const origin = source === undefined && fallback.state.status === "ok" ? fallback.state.data : source;
  const bulk = useBulkDrafts(api, week, pages.reload, scope);

  function toggle(userId: string) {
    const next = new Set(chosen);
    if (!next.delete(userId) && next.size < LIMIT) next.add(userId);
    setChosen(next);
  }

  function start() {
    const targets = [...chosen].flatMap((userId) => {
      // 같은 사람의 여러 강좌는 한 명이다. 안내할 수 있는 강좌 가운데 하나로 요청한다.
      const merged = mergeCourses(pages.items.filter((item) => item.userId === userId && item.available));
      return merged === null ? [] : [{ userId, courseId: merged.courseId }];
    });
    setChosen(new Set());
    bulk.start(targets);
  }

  function draftLink(item: SupportItem): string {
    const query = new URLSearchParams({ kind: "personal", userId: item.userId, courseId: item.courseId, ...week });
    return `/reports?${query}#new`;
  }

  return (
    <section aria-label="학습자 목록">
      <Caption aside={origin !== undefined && <p>{sourceName(origin)}</p>}>
        <FilterText
          label="안내"
          choices={AVAILABLE_CHOICES}
          value={all ? "all" : null}
          onSelect={(available) => {
            select({ available });
          }}
        />
      </Caption>
      <CourseFailure courses={filters.courses} />
      {source === undefined && fallback.state.status === "failed" && (
        <LoadFailure error={fallback.state.error} onRetry={fallback.reload} />
      )}
      <Results bulk={bulk} />
      <LearnerTable
        filters={filters}
        pages={pages}
        chosen={requester ? chosen : null}
        running={bulk.running}
        onToggle={toggle}
        draftLink={draftLink}
      />
      {pages.status === "loading" && <LoadingLine />}
      {pages.status === "failed" && <LoadFailure error={pages.error} onRetry={pages.reload} />}
      {pages.status === "ok" && pages.items.length === 0 && (
        <p className="mt-4 text-lead text-text-2">
          {all || type !== null || courseId !== null
            ? "조건에 맞는 학습자가 없어요."
            : "지금 안내할 수 있는 사람이 없어요. 위의 ‘지금 안내할 수 있는 사람’을 누르면 모두와 그 이유를 볼 수 있어요."}
        </p>
      )}
      {pages.items.length > 0 && requester && (
            <div className="sticky bottom-0 mt-3 flex flex-wrap items-center gap-3 border-t border-ink bg-white py-3">
              <p className="grow font-kr text-body text-text-2">
                {chosen.size === 0
                  ? `안내할 사람을 골라 주세요 · 한 번에 ${LIMIT}명까지`
                  : `${chosen.size}명 선택 · 한 번에 ${LIMIT}명까지`}
              </p>
              <button type="button" className="btn primary" disabled={chosen.size === 0 || bulk.running} onClick={start}>
                초안 만들기
              </button>
            </div>
      )}
    </section>
  );
}

interface Props {
  api: ReportsApi;
  analytics: AnalyticsApi;
  role: Role;
}

/** 지원 대상과 안내 여부. 교육자는 골라서 안내 초안을 만들고 교육 관리자는 읽는다. */
export function LearnersPage({ api, analytics, role }: Props) {
  const analysis = useAnalysis(analytics);
  const { params, batch, weeks, week, select } = analysis;
  const courseId = params.get("courseId");
  const type = TYPES.find((name) => name === params.get("type")) ?? null;
  const all = params.get("available") === "all";
  const loadCourses = useCallback<LoadPage<Course>>(
    async (cursor, signal) => {
      if (week === null) throw new Error("주를 고르지 않았다");
      return analytics.courses(week, "100", cursor, signal);
    },
    [analytics, week],
  );
  const courses = usePages(week && loadCourses);
  return (
    <>
      <Bar
        aside={
          <WeekFilter
            weeks={weeks}
            value={week?.weekStart ?? null}
            onSelect={(weekStart) => {
              select({ weekStart });
            }}
          />
        }
      />
      <div className="mt-6.5">
        <ScreenTitle name="학습자" />
        <p className="mt-1.5 text-meta text-text-2">
          학습을 쉬고 있어 안내가 필요한 사람이에요. 쉬는 이유는 기록만으로 알 수 없어요.
        </p>
      </div>
      <BasisNotice analysis={analysis} role={role} weekly />
      {week && (
        <Learners
          analytics={analytics}
          source={batch?.source}
          api={api}
          week={week}
          filters={{ courses, courseId, type, all, select }}
          requester={role === "REQUESTER"}
        />
      )}
    </>
  );
}
