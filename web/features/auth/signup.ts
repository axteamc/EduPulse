/** 시연판 회원가입 API. 빌드할 때 VITE_SIGNUP=1을 준 화면에서만 쓴다. */

import type { Request } from "../../shared/http/client.ts";
import { isRecord, readJson, REQUEST_TIMEOUT_MS, send } from "../../shared/http/errors.ts";

export const SIGNUP = import.meta.env.VITE_SIGNUP === "1";
export const MIN_PASSWORD = 8;

const BASE = "/api/v1/signups";
const STAFF = ["REQUESTER", "APPROVER"] as const;
export type StaffRole = (typeof STAFF)[number];

export const STAFF_NAMES: Record<StaffRole, string> = { REQUESTER: "교육자", APPROVER: "교육 관리자" };

export interface Organization {
  id: string;
  name: string;
}

export interface SignupForm {
  email: string;
  password: string;
  orgId: string;
  role: StaffRole;
}

export interface Waiting {
  id: string;
  email: string;
  orgId: string;
  role: StaffRole;
}

function parseItems<T>(body: unknown, parse: (item: Record<string, unknown>) => T | null): T[] | null {
  if (!isRecord(body) || !Array.isArray(body.items)) return null;
  const items = body.items.map((item: unknown) => (isRecord(item) ? parse(item) : null));
  return items.every((item) => item !== null) ? items : null;
}

const browserFetch: typeof fetch = (input, init) => window.fetch(input, init);

export async function loadOrganizations(signal: AbortSignal): Promise<Organization[]> {
  const response = await send(browserFetch, `${BASE}/organizations`, { cache: "no-store", signal });
  return readJson(response, (body) =>
    parseItems(body, ({ id, name }) => (typeof id === "string" && typeof name === "string" ? { id, name } : null)),
  );
}

export async function requestAccount(form: SignupForm): Promise<void> {
  const response = await send(browserFetch, BASE, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(form),
    cache: "no-store",
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });
  await readJson(response, (body) => (isRecord(body) && body.state === "PENDING" ? true : null));
}

export async function loadWaiting(request: Request, signal: AbortSignal): Promise<Waiting[]> {
  const response = await request(BASE, { signal });
  return readJson(response, (body) =>
    parseItems(body, ({ id, email, orgId, role }) => {
      const staff = STAFF.find((name) => name === role);
      return typeof id === "string" && typeof email === "string" && typeof orgId === "string" && staff
        ? { id, email, orgId, role: staff }
        : null;
    }),
  );
}

export async function decide(request: Request, id: string, action: "approve" | "reject"): Promise<void> {
  const response = await request(`${BASE}/${encodeURIComponent(id)}/${action}`, {
    method: "POST",
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });
  await readJson(response, (body) => (isRecord(body) && body.id === id ? true : null));
}
