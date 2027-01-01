/** 이력과 모델 호출의 조회 조건. 주소의 쿼리가 원본이고 날짜는 KST 달력 날짜다. */

import { useState } from "react";
import { useSearchParams } from "react-router";
import { isUuid } from "../../shared/http/shape.ts";
import { addDays } from "../../shared/weeks.ts";

export interface Period {
  /** 포함. */
  from: string;
  /** 미포함. */
  until: string;
}

export interface Conditions extends Period {
  /** 빈 글자면 모든 리포트. */
  reportId: string;
}

export const MAX_DAYS = 90;
const DEFAULT_DAYS = 30;
const DATE = /^\d{4}-\d{2}-\d{2}$/;
const seoul = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Seoul" });

export const seoulDate = (at: Date) => seoul.format(at);

/** day를 포함해 days일 동안의 기간. */
export function daysUntil(day: string, days: number): Period {
  const until = addDays(day, 1);
  return { from: addDays(until, -days), until };
}

export const isDate = (text: string) =>
  DATE.test(text) && !Number.isNaN(Date.parse(text)) && addDays(text, 0) === text;

/** 요청할 수 없는 조건의 이유. 요청할 수 있으면 null이다. */
export function conditionProblem({ from, until, reportId }: Conditions): string | null {
  if (!isDate(from) || !isDate(until) || from >= until || until > addDays(from, MAX_DAYS)) {
    return `시작일과 종료일을 순서대로 골라 주세요. 한 번에 ${MAX_DAYS}일까지 볼 수 있어요.`;
  }
  if (reportId !== "" && !isUuid(reportId)) {
    return "찾는 보고서가 없어요. 모든 보고서를 보거나 보고서 화면에서 다시 열어 주세요.";
  }
  return null;
}

/** 이력 화면의 주소. */
export function historyLink({ from, until }: Period, reportId: string): string {
  return `/reports/history?${new URLSearchParams({ from, until, reportId })}`;
}

/** 주소의 조건. 기간이 없으면 오늘까지 30일이다. */
export function useConditions() {
  const [params, setParams] = useSearchParams();
  const [recent] = useState(() => daysUntil(seoulDate(new Date()), DEFAULT_DAYS));
  const given = params.has("from") || params.has("until");
  const from = given ? (params.get("from") ?? "") : recent.from;
  const until = given ? (params.get("until") ?? "") : recent.until;
  const reportId = params.get("reportId") ?? "";
  return {
    from,
    until,
    reportId,
    apply: (next: Conditions) => {
      setParams({ from: next.from, until: next.until, ...(next.reportId !== "" && { reportId: next.reportId }) });
    },
  };
}
