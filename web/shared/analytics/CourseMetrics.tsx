import { useCallback } from "react";
import { type LoadPage, usePages } from "../../shared/http/usePages.ts";
import { LoadFailure, LoadingLine } from "../../shared/ui/LoadFailure.tsx";
import { MoreRows } from "../../shared/ui/MoreRows.tsx";
import { ScrollX } from "../../shared/ui/ScrollX.tsx";
import type { AnalyticsApi, Course, Week } from "./api.ts";
import { count, decimal } from "../../shared/format.ts";
import { DecimalCell } from "../../shared/ui/parts.tsx";

/** 배정 강의만 있는 교육자의 주간 지표. 기관 합계는 볼 수 없어 강의마다 보인다. */
export function CourseMetrics({ api, week }: { api: AnalyticsApi; week: Week }) {
  const load = useCallback<LoadPage<Course>>((cursor, signal) => api.courses(week, null, cursor, signal), [api, week]);
  const pages = usePages(load);
  return (
    <section aria-label="강의별 주간 지표">
      {pages.status === "loading" && <LoadingLine />}
      {pages.status === "failed" && <LoadFailure error={pages.error} onRetry={pages.reload} />}
      {pages.status === "ok" && pages.items.length === 0 && (
        <p className="text-lead text-text-2">맡은 강의에 이 주까지 학습 기록이 없어요.</p>
      )}
      {pages.items.length > 0 && (
        <>
          <ScrollX>
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">강의</th>
                  <th scope="col" className="num">학습한 사람 / 전체</th>
                  <th scope="col" className="num">학습 참여율</th>
                  <th scope="col" className="num">한 번에 공부한 시간(분)</th>
                  <th scope="col" className="num">평균 진도율(%)</th>
                </tr>
              </thead>
              <tbody>
                {pages.items.map(({ courseId, metrics }) => (
                  <tr key={courseId}>
                    <td className="key">{courseId}</td>
                    <td className="num">{`${count(metrics.active)} / ${count(metrics.observed)}명`}</td>
                    {metrics.activeRate === null ? (
                      <td className="num none">자료 없음</td>
                    ) : (
                      <td className="num">{decimal(metrics.activeRate)}%</td>
                    )}
                    <DecimalCell value={metrics.meanMinutes} />
                    <DecimalCell value={metrics.meanProgress} />
                  </tr>
                ))}
              </tbody>
            </table>
          </ScrollX>
          <MoreRows pages={pages} unit="개" />
        </>
      )}
    </section>
  );
}
