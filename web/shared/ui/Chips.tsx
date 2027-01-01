import type { ReactNode } from "react";

export interface Choice<T extends string | null> {
  value: T;
  label: string;
  /** 라벨 뒤의 건수. */
  count?: string;
  /** 보이지만 고를 수 없다. 이유는 칩 밖에 글로 쓴다. */
  disabled?: boolean;
  /** 처분이 아닌 경고(점선). */
  dashed?: boolean;
}

interface Props<T extends string | null> {
  label: string;
  choices: readonly Choice<T>[];
  value: T;
  onSelect: (value: T) => void;
  children?: ReactNode;
}

/** 하나를 고르는 필터 칩(DESIGN §6.2). */
export function Chips<T extends string | null>({ label, choices, value, onSelect, children }: Props<T>) {
  return (
    <div role="group" aria-label={label} className="flex gap-0.5">
      {choices.map((choice) => (
        <button
          key={choice.value ?? ""}
          type="button"
          className={choice.dashed ? "chip border-dashed" : "chip"}
          aria-pressed={choice.value === value}
          disabled={choice.disabled}
          onClick={() => {
            if (choice.value !== value) onSelect(choice.value);
          }}
        >
          {choice.label}
          {choice.count !== undefined && <b className="font-medium">{` ${choice.count}`}</b>}
        </button>
      ))}
      {children}
    </div>
  );
}
