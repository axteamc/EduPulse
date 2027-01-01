/** 비용 표기. 서버가 보낸 소수의 원문을 글자로 다뤄 자리를 잃지 않는다. */

import type { Reviver } from "../../shared/http/errors.ts";

const AMOUNTS = new Set(["costUsd", "knownCostUsd"]);

/** 비용만 숫자 대신 원문 글자로 받는다. 원문을 주지 않는 브라우저에서는 8자리로 고친다. */
export const keepAmounts: Reviver = (key, value, context) =>
  AMOUNTS.has(key) && typeof value === "number" ? (context?.source ?? value.toFixed(8)) : value;

const MICRO_CENT = 1_000_000n;

/** 소수 둘째 자리까지 반올림(HALF_UP)하고 천 단위를 끊는다. */
export function cents(amount: string): string {
  const [whole = "0", fraction = ""] = amount.split(".");
  const units = BigInt(whole + fraction.padEnd(8, "0").slice(0, 8));
  const rounded = (units + MICRO_CENT / 2n) / MICRO_CENT;
  const rest = (rounded % 100n).toString().padStart(2, "0");
  return `${(rounded / 100n).toLocaleString("ko-KR")}.${rest}`;
}
