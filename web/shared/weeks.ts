/** 배치 기간 안의 완전한 주(요구사항 §4). 날짜는 모두 KST 달력 날짜 문자열이다. */

const DAY = 86_400_000;
const KST = 9 * 3_600_000;

const toDay = (date: string) => Date.parse(date) / DAY;
const toDate = (day: number) => new Date(day * DAY).toISOString().slice(0, 10);

export function addDays(date: string, days: number): string {
  return toDate(toDay(date) + days);
}

/** 월요일 시작이고 [from, until) 안에 있으며 이미 끝난 주. 최근 주가 앞에 온다. */
export function completeWeeks(from: string, until: string, now: number): string[] {
  const today = Math.floor((now + KST) / DAY);
  const first = toDay(from);
  const last = Math.min(toDay(until), today) - 7;
  const weeks: string[] = [];
  // 1970-01-01은 목요일이라 3을 더하면 월요일이 0이 된다.
  for (let day = last - ((((last + 3) % 7) + 7) % 7); day >= first; day -= 7) weeks.push(toDate(day));
  return weeks;
}
