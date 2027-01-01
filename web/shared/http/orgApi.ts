/** 기관 아래 JSON API의 공통 호출. 응답 모양을 확인해 돌려준다. */

import type { Request } from "./client.ts";
import { readJson, type Reviver } from "./errors.ts";
import type { Guard } from "./shape.ts";

export function createOrgApi(request: Request, orgId: string) {
  const base = `/api/v1/orgs/${encodeURIComponent(orgId)}`;

  async function call<T>(guard: Guard<T>, path: string, init: RequestInit, reviver?: Reviver): Promise<T> {
    const response = await request(base + path, init);
    return readJson(response, (body) => (guard(body) ? body : null), reviver);
  }

  return {
    /** 값이 null인 조건은 보내지 않는다. */
    get: <T>(
      guard: Guard<T>,
      path: string,
      query: Record<string, string | null>,
      signal: AbortSignal,
      reviver?: Reviver,
    ) => {
      const given = Object.entries(query).filter((entry): entry is [string, string] => entry[1] !== null);
      const search = new URLSearchParams(given).toString();
      return call(guard, `${path}${search && "?"}${search}`, { signal }, reviver);
    },
    /** 같은 의도를 다시 보낼 때는 같은 key를 준다. */
    write: <T>(guard: Guard<T>, method: string, path: string, body: object, key: string, signal: AbortSignal) =>
      call(guard, path, {
        method,
        headers: { "Content-Type": "application/json", "Idempotency-Key": key },
        body: JSON.stringify(body),
        signal,
      }),
  };
}
