import { useId, useState } from "react";
import { addDays } from "../../shared/weeks.ts";
import { type Conditions, conditionProblem, isDate } from "./period.ts";

interface Props {
  /** 주소에 적힌 지금 조건. */
  applied: Conditions;
  onApply: (next: Conditions) => void;
}

const box = "flex min-w-0 flex-col gap-1.5 rounded-xs border border-line bg-tile px-2.5 py-2";
const input = "h-10 w-full min-w-0 border-b border-ink bg-transparent text-lead pointer-coarse:min-h-11";

/** 조건은 끝나는 날을 포함하지 않지만 화면에는 마지막 날을 보인다. */
const lastDay = (until: string) => (isDate(until) ? addDays(until, -1) : "");
const afterDay = (day: string) => (isDate(day) ? addDays(day, 1) : "");

/** 볼 기간. 두 날짜를 함께 고치므로 "보기"를 눌러야 적용한다. 보고서 하나만 볼 때는 전체로 돌아갈 수 있다. */
export function ConditionForm({ applied, onApply }: Props) {
  const [seen, setSeen] = useState(applied);
  const [draft, setDraft] = useState(applied);
  const [problem, setProblem] = useState(() => conditionProblem(applied));
  const id = useId();
  if (seen.from !== applied.from || seen.until !== applied.until || seen.reportId !== applied.reportId) {
    // 뒤로가기처럼 주소가 바뀌면 입력도 그 조건으로 맞춘다.
    setSeen(applied);
    setDraft(applied);
    setProblem(conditionProblem(applied));
  }
  const describedBy = problem === null ? undefined : `${id}-problem`;
  const change = (part: Partial<Conditions>) => {
    setDraft({ ...draft, ...part });
  };
  return (
    <form
      aria-label="볼 기간"
      noValidate
      className="mt-5.5"
      onSubmit={(event) => {
        event.preventDefault();
        const found = conditionProblem(draft);
        setProblem(found);
        if (found === null) onApply(draft);
      }}
    >
      <div
        className="grid items-end gap-2 nav:grid-cols-[repeat(2,minmax(0,14rem))_auto_auto] nav:justify-start"
      >
        <div className={box}>
          <label htmlFor={`${id}-from`} className="text-meta text-text-2">
            언제부터
          </label>
          <input
            id={`${id}-from`}
            type="date"
            className={input}
            value={draft.from}
            aria-describedby={describedBy}
            onChange={(event) => {
              change({ from: event.target.value });
            }}
          />
        </div>
        <div className={box}>
          <label htmlFor={`${id}-until`} className="text-meta text-text-2">
            언제까지
          </label>
          <input
            id={`${id}-until`}
            type="date"
            className={input}
            value={lastDay(draft.until)}
            aria-describedby={describedBy}
            onChange={(event) => {
              change({ until: afterDay(event.target.value) });
            }}
          />
        </div>
        <button type="submit" className="btn">
          보기
        </button>
        {applied.reportId !== "" && (
          <button
            type="button"
            className="btn"
            onClick={() => {
              onApply({ ...applied, reportId: "" });
            }}
          >
            모든 보고서 보기
          </button>
        )}
      </div>
      {problem !== null && (
        <p id={`${id}-problem`} role="alert" className="mt-1.5 text-body text-accent">
          {problem}
        </p>
      )}
    </form>
  );
}
