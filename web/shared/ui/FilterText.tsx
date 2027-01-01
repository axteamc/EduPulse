import { type KeyboardEvent, type ReactNode, useEffect, useId, useRef, useState } from "react";
import type { Choice } from "./Chips.tsx";

const WIDTH = 224;
const HEIGHT = 304;
const GAP = 4;
const STEPS: Partial<Record<string, (at: number, last: number) => number>> = {
  ArrowDown: (at, last) => (at === last ? 0 : at + 1),
  ArrowUp: (at, last) => (at <= 0 ? last : at - 1),
  Home: () => 0,
  End: (_, last) => last,
};

interface Props<T extends string | null> {
  /** 무엇을 고르는지. 보조 기기가 지금 값과 함께 읽는다. */
  label: string;
  choices: readonly Choice<T>[];
  value: T;
  onSelect: (value: T) => void;
  /** 전체를 보고 있을 때의 글자. 표 머리글자처럼 이름이 곧 필터일 때 쓴다. */
  idle?: string;
  /** 선택지 뒤에 붙는 행동. */
  children?: ReactNode;
}

/** 글자가 곧 필터다. 누르면 다음 값으로 바뀌고, 옆의 화살표를 누르면 아래에 전체 선택지가 뜬다. */
export function FilterText<T extends string | null>({ label, choices, value, onSelect, idle, children }: Props<T>) {
  const id = useId();
  const menu = useRef<HTMLSpanElement>(null);
  const arrow = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const at = choices.findIndex((choice) => choice.value === value);
  const current = choices[at];
  const next = choices[(at + 1) % choices.length];
  const text = value === null && idle !== undefined ? idle : (current?.label ?? `${label} 고르기`);

  // 화면에 고정된 창이라 바탕이 움직이면 글자와 떨어진다. 그때는 닫는다.
  useEffect(() => {
    if (!open) return;
    const close = (event: Event) => {
      if (event.target !== menu.current) menu.current?.hidePopover();
    };
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => {
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
    };
  }, [open]);

  if (next === undefined || (choices.length === 1 && current !== undefined && !children)) return text;

  function place() {
    const box = arrow.current?.parentElement?.getBoundingClientRect();
    if (box === undefined || menu.current === null) return;
    const { style } = menu.current;
    style.left = `${Math.max(GAP, Math.min(box.left, window.innerWidth - WIDTH - GAP))}px`;
    const above = box.bottom + HEIGHT > window.innerHeight && box.top > window.innerHeight - box.bottom;
    style.top = above ? "auto" : `${box.bottom + GAP}px`;
    style.bottom = above ? `${window.innerHeight - box.top + GAP}px` : "auto";
  }

  function move(event: KeyboardEvent) {
    if (event.key === "Tab") menu.current?.hidePopover();
    const step = STEPS[event.key];
    if (step === undefined) return;
    event.preventDefault();
    const items = [...(menu.current?.querySelectorAll("button") ?? [])];
    const from = items.findIndex((item) => item === document.activeElement);
    items[step(from, items.length - 1)]?.focus();
  }

  return (
    <span className="filter" data-open={open || undefined}>
      <button
        type="button"
        className={value === null && idle !== undefined ? "filter-text" : "filter-text font-medium text-ink"}
        aria-label={text === label ? `${label}: 전체` : `${label}: ${text}`}
        title={`누르면 ‘${next.label}’`}
        onClick={() => {
          onSelect(next.value);
        }}
      >
        {text}
      </button>
      <button
        ref={arrow}
        type="button"
        className="filter-arrow"
        aria-label={`${label} 목록에서 고르기`}
        aria-haspopup="menu"
        aria-expanded={open}
        popoverTarget={id}
      >
        <span aria-hidden="true" />
      </button>
      <span
        ref={menu}
        id={id}
        popover="auto"
        role="menu"
        aria-label={label}
        className="filter-menu"
        onBeforeToggle={(event) => {
          if (event.newState === "open") place();
        }}
        onToggle={(event) => {
          const shown = event.newState === "open";
          setOpen(shown);
          if (!shown) return;
          const chosen = menu.current?.querySelector<HTMLElement>('[aria-checked="true"]');
          (chosen ?? menu.current?.querySelector("button"))?.focus();
        }}
        onKeyDown={move}
      >
        {choices.map((choice) => (
          <button
            key={choice.value ?? ""}
            type="button"
            role="menuitemradio"
            aria-checked={choice.value === value}
            className="filter-item"
            onClick={() => {
              menu.current?.hidePopover();
              if (choice.value !== value) onSelect(choice.value);
            }}
          >
            {choice.label}
            {choice.count !== undefined && <small>{choice.count}</small>}
          </button>
        ))}
        {children}
      </span>
    </span>
  );
}
