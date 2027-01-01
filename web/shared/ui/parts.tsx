/** 여러 화면이 같이 쓰는 배치(DESIGN §5·§6). */

import type { ReactNode } from "react";
import { Link } from "react-router";
import { ScreenTitle } from "./ScreenTitle.tsx";
import { decimal } from "../format.ts";

/** 화면 맨 위의 고르기 줄. */
export function Bar({ children, aside }: { children?: ReactNode; aside?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-3 text-meta text-text-2">
      {children && <p>{children}</p>}
      {aside}
    </div>
  );
}

/** 섹션 라벨 줄. 왼쪽은 무엇, 오른쪽은 기준이다. */
export function Caption({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
  return (
    <div className="mt-10 mb-3 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 text-meta text-text-2">
      <p className="font-kr text-h3 font-medium text-ink">{children}</p>
      {aside}
    </div>
  );
}

interface BandProps {
  label: string;
  children: ReactNode;
  to: string;
  /** 띠에서 갈 곳. */
  action: string;
}

/** 경보 띠. 사람이 볼 것이 있을 때만, 화면에 하나만 그린다(DESIGN §6.4). */
export function Band({ label, children, to, action }: BandProps) {
  return (
    <div
      role="status"
      className="mt-1 grid items-center gap-4 rounded-xs bg-accent px-5 py-4.5 text-white nav:grid-cols-[minmax(0,1fr)_auto]"
    >
      <div>
        <p className="mb-1.5 text-label text-white/73">{label}</p>
        <p className="font-kr text-band leading-read font-light tracking-krb">{children}</p>
      </div>
      <Link
        to={to}
        className="inline-flex h-11 items-center justify-self-start rounded-pill bg-white px-5 font-kr text-ui font-medium text-ink"
      >
        {action}
      </Link>
    </div>
  );
}

export interface Figure {
  /** null이면 값 대신 none 문구를 쓴다. */
  value: string | null;
  unit: string;
  none?: string;
}

interface HeroProps {
  name: string;
  heading?: string;
  lead: ReactNode;
  /** 아직 모르면 undefined. */
  figure: Figure | undefined;
  note?: ReactNode;
  children?: ReactNode;
}

/** 화면에서 가장 큰 숫자. */
export function HeroFigure({ figure }: { figure: Figure | undefined }) {
  if (figure === undefined) return null;
  if (figure.value === null) {
    return (
      <p data-testid="hero" className="hero-figure none">
        {figure.none ?? "자료 없음"}
      </p>
    );
  }
  return (
    <p data-testid="hero" className={figure.value.length > 6 ? "hero-figure long" : "hero-figure"}>
      {figure.value}
      <sup>{figure.unit}</sup>
    </p>
  );
}

/** 화면 제목과 가장 큰 숫자 하나. 제목은 자료를 기다리는 동안에도 같은 자리에 둔다. */
export function Hero({ name, heading = name, lead, figure, note, children }: HeroProps) {
  return (
    <div className="mt-6.5 grid gap-6 nav:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)] nav:items-end">
      <div className="hero-left min-w-0">
        <ScreenTitle name={name} heading={heading} />
        <p className="mt-1.5 text-meta text-text-2">{lead}</p>
        <HeroFigure figure={figure} />
        {note && <p className="mt-3 text-meta text-text-2">{note}</p>}
      </div>
      {children}
    </div>
  );
}

interface TileProps {
  label: string;
  /** null이면 값 대신 none 문구를 쓴다. */
  value: string | null;
  unit?: string;
  none?: string;
  note: ReactNode;
  tone?: "pale" | "accent" | undefined;
  wide?: boolean;
}

export function Tile({ label, value, unit, none = "자료 없음", note, tone, wide = false }: TileProps) {
  return (
    <div role="group" aria-label={label} className={tone ? `tile ${tone}` : "tile"}>
      <small>{label}</small>
      {value === null ? (
        <b className="none">{none}</b>
      ) : (
        <b className={wide ? "wide" : undefined}>
          {value}
          {unit && <i>{unit}</i>}
        </b>
      )}
      <em>{note}</em>
    </div>
  );
}

export function ShortWindowNote() {
  return (
    <p className="mt-2 text-meta text-text-2">
      자료가 2주보다 짧아서 오래 쉰 사람과 진도가 멈춘 사람은 아직 알 수 없어요.
    </p>
  );
}

export const pairGrid = "grid min-w-0 gap-1 pair:grid-cols-[repeat(2,minmax(0,1fr))]";
export const quadGrid = "grid grid-cols-[repeat(2,minmax(0,1fr))] gap-1 nav:grid-cols-[repeat(4,minmax(0,1fr))]";

/** 표의 숫자 칸. 분모가 0이면 "자료 없음"이다. */
export function DecimalCell({ value }: { value: number | null }) {
  return value === null ? <td className="num none">자료 없음</td> : <td className="num">{decimal(value)}</td>;
}
