/** 값 표기(DESIGN §7). 값이 없으면 null을 돌려주고 화면이 글자로 바꾼다. */

import { addDays } from "./weeks.ts";

const whole = new Intl.NumberFormat("ko-KR");
const twoPlaces = new Intl.NumberFormat("ko-KR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const seoul = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

export const count = (value: number) => whole.format(value);
export const decimal = (value: number) => twoPlaces.format(value);

/** 파일 크기. 1 MB보다 작으면 KB로 올려 쓴다. */
export const fileSize = (bytes: number) =>
  bytes < 1024 * 1024 ? `${count(Math.ceil(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;

/** 예: 2월 9일 */
export function dayName(date: string): string {
  const [, month = "", day = ""] = date.split("-");
  return `${Number(month)}월 ${Number(day)}일`;
}

/** 예: 2026년 2월 9일 */
export const fullDate = (date: string) => `${date.slice(0, 4)}년 ${dayName(date)}`;

/** 기준 날짜와 해가 같으면 연도를 뺀다. */
export function shortDate(date: string, near: string): string {
  return date.slice(0, 4) === near.slice(0, 4) ? dayName(date) : fullDate(date);
}

/** 기준 날짜와 달까지 같으면 날만 쓴다. */
const endDate = (date: string, start: string) =>
  date.slice(0, 7) === start.slice(0, 7) ? `${Number(date.slice(8))}일` : shortDate(date, start);

/** [from, until)을 마지막 날을 포함한 기간으로 쓴다. 예: 2026년 2월 9일 ~ 15일 */
export function period(from: string, until: string): string {
  return `${fullDate(from)} ~ ${endDate(addDays(until, -1), from)}`;
}

/** 월요일로 시작하는 한 주. 예: 2월 9일 ~ 15일 */
export const weekRange = (weekStart: string) => `${dayName(weekStart)} ~ ${endDate(addDays(weekStart, 6), weekStart)}`;

/** 연도를 붙인 한 주. */
export const weekFullRange = (weekStart: string) => period(weekStart, addDays(weekStart, 7));

/** 시각을 한국 시간으로. 예: 2월 24일 09:12 */
export function moment(iso: string): string {
  const parts = new Map(seoul.formatToParts(new Date(iso)).map((part) => [part.type, part.value]));
  const part = (name: Intl.DateTimeFormatPartTypes) => parts.get(name) ?? "";
  return `${Number(part("month"))}월 ${Number(part("day"))}일 ${part("hour")}:${part("minute")}`;
}

/** 고르는 주의 이름. 가장 최근 주와 해가 다르면 연도를 붙인다. */
export function weekChoice(week: string, latest = week): string {
  const label = `${week.slice(0, 4) === latest.slice(0, 4) ? "" : `${week.slice(0, 4)}년 `}${weekRange(week)}`;
  return week === latest ? `${label} · 가장 최근` : label;
}

/** 서버와 같이 글자(코드 포인트) 수로 센다. */
export const lengthOf = (text: string) => Array.from(text).length;
