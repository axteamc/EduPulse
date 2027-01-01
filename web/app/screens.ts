import { SIGNUP } from "../features/auth/signup.ts";
import type { Role } from "../features/auth/session.ts";

export interface Screen {
  path: string;
  /** 화면 안 이동과 권한 안내에 쓰는 이름. */
  label: string;
  /** 화면 제목. 이름과 다를 때만 둔다. */
  title?: string;
  roles: readonly Role[];
  /** 교육자 가운데 기관 전체를 배정받은 보고 담당에게만 연다. */
  leadOnly?: true;
}

export interface MenuItem {
  label: string;
  /** 첫 화면이 메뉴의 도착지다. 둘 이상 볼 수 있으면 화면 안에서 옮겨 다닌다. */
  screens: readonly Screen[];
}

const STAFF: readonly Role[] = ["REQUESTER", "APPROVER"];
const EVERYONE: readonly Role[] = [...STAFF, "ADMIN"];

export const HOME = "/home";
export const REPORTS = "/reports";
export const APPROVALS = "/reports/approvals";
export const HISTORY = "/reports/history";
export const SIGNUPS = "/signups";

/** 메뉴 순서이자 화면 허용표(화면계약_v2 §6). 서버 권한은 API가 따로 판정한다. */
export const menus: readonly MenuItem[] = [
  { label: "홈", screens: [{ path: HOME, label: "홈", roles: STAFF }] },
  { label: "학습자", screens: [{ path: "/learners", label: "학습자", roles: STAFF }] },
  { label: "강의", screens: [{ path: "/courses", label: "강의", roles: EVERYONE }] },
  {
    label: "보고서",
    screens: [
      { path: REPORTS, label: "전체 보고서", title: "보고서", roles: EVERYONE },
      { path: APPROVALS, label: "승인할 보고서", roles: ["APPROVER"] },
      { path: HISTORY, label: "지난 기록", roles: EVERYONE },
    ],
  },
  { label: "AI 사용 기록", screens: [{ path: "/llm-logs", label: "AI 사용 기록", roles: ["ADMIN"] }] },
  {
    label: "학습 자료",
    screens: [
      { path: "/settings/imports", label: "받아온 자료", roles: ["REQUESTER"], leadOnly: true },
      { path: "/settings/quality", label: "자료 상태", roles: EVERYONE, leadOnly: true },
    ],
  },
  // 시연판에만 있다.
  ...(SIGNUP
    ? [{ label: "가입 신청", screens: [{ path: SIGNUPS, label: "가입 신청", roles: ["ADMIN"] as const }] }]
    : []),
];

/** 주소에 해당하는 화면. 메뉴의 현재 위치와 본문이 이 판정 하나를 같이 쓴다. */
export function screenAt(pathname: string): Screen | undefined {
  const path = pathname.replace(/\/+$/, "");
  return menus.flatMap(({ screens }) => screens).find((screen) => screen.path === path);
}

/** lead는 보고 담당인지. 교육자가 아니면 배정과 무관하다. */
export function allowed(screen: Screen, role: Role, lead: boolean): boolean {
  return screen.roles.includes(role) && (role !== "REQUESTER" || !screen.leadOnly || lead);
}

/** 로그인 뒤 첫 화면. 홈 API가 없는 시스템 관리자는 이력이다. */
export const firstPath = (role: Role) => (role === "ADMIN" ? HISTORY : HOME);

/** 옛 주소와 새 화면에 없는 조건. */
const MOVED = new Map<string, { to: string; drop?: readonly string[] }>([
  ["/dashboard", { to: HOME }],
  ["/risk-users", { to: "/learners", drop: ["band", "stalled"] }],
  ["/diagnostics", { to: "/courses", drop: ["code"] }],
  ["/approvals", { to: APPROVALS }],
  ["/history", { to: HISTORY }],
  ["/imports", { to: "/settings/imports" }],
  ["/quality", { to: "/settings/quality" }],
]);

/** 옛 주소를 조건을 유지한 새 주소로 바꾼다. 옛 주소가 아니면 null이다. */
export function movedPath(pathname: string, search: string, role: Role): string | null {
  const path = pathname.replace(/\/+$/, "");
  const found = MOVED.get(path);
  if (found === undefined) return null;
  const replaced = path === "/dashboard" ? firstPath(role) : found.to;
  const dropped = replaced === found.to ? (found.drop ?? []) : ["batchId", "weekStart"];
  const query = new URLSearchParams(search);
  for (const name of dropped) query.delete(name);
  return query.size > 0 ? `${replaced}?${query}` : replaced;
}
