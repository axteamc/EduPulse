/** 응답 본문이 OpenAPI 모양인지 확인하는 작은 검사기. 타입은 검사에서 끌어낸다. */

import { isRecord } from "./errors.ts";

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
export const isUuid = (text: string) => UUID.test(text);

export type Guard<T> = (value: unknown) => value is T;
export type Shape<G> = G extends Guard<infer T> ? T : never;

export const isText: Guard<string> = (value) => typeof value === "string";
export const isNumber: Guard<number> = (value) => typeof value === "number";
export const isBoolean: Guard<boolean> = (value) => typeof value === "boolean";

export function nullable<T>(guard: Guard<T>): Guard<T | null> {
  return (value): value is T | null => value === null || guard(value);
}

export function oneOf<const T extends string>(...names: T[]): Guard<T> {
  return (value): value is T => names.some((name) => name === value);
}

export function listOf<T>(guard: Guard<T>): Guard<T[]> {
  return (value): value is T[] => Array.isArray(value) && value.every(guard);
}

export function shape<T extends Record<string, unknown>>(
  guards: { [K in keyof T]: Guard<T[K]> },
): Guard<T> {
  const fields = Object.entries<Guard<unknown>>(guards);
  return (value): value is T => isRecord(value) && fields.every(([name, guard]) => guard(value[name]));
}

export interface Page<T> {
  items: T[];
  nextCursor: string | null;
}

export function pageOf<T>(guard: Guard<T>): Guard<Page<T>> {
  return shape({ items: listOf(guard), nextCursor: nullable(isText) });
}
