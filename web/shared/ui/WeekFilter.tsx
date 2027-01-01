import type { Choice } from "./Chips.tsx";
import { FilterText } from "./FilterText.tsx";
import { weekChoice } from "../format.ts";

interface Props {
  /** 최근 순. */
  weeks: string[];
  value: string | null;
  onSelect: (week: string) => void;
}

/** 보고 있는 주. 누르면 한 주 앞으로 가고 가장 오래된 주 다음은 가장 최근 주다. */
export function WeekFilter({ weeks, value, onSelect }: Props) {
  if (weeks.length === 0) return null;
  const choices = weeks.map((week): Choice<string | null> => ({ value: week, label: weekChoice(week, weeks[0]) }));
  return (
    <FilterText
      label="주 선택"
      choices={choices}
      value={value}
      onSelect={(week) => {
        if (week !== null) onSelect(week);
      }}
    />
  );
}
