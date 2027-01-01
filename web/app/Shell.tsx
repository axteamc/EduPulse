import { ImportsPage, QualityPage, CoursesPage, ReportsPage, ApprovalsPage, ReportDetail } from "./rolePages.tsx";
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { Link, Navigate, NavigationType, useLocation, useNavigate, useNavigationType } from "react-router";
import { type AnalyticsApi, createAnalyticsApi } from "../shared/analytics/api.ts";
import { DataBasis } from "../shared/analytics/DataBasis.tsx";



import { createDeliveryApi, type DeliveryApi } from "../features/delivery/api.ts";
import { DeliveryContext } from "../features/delivery/context.ts";
import { DeliveryPanel } from "../features/delivery/DeliveryPanel.tsx";
import { OrgPicker } from "../features/auth/OrgPicker.tsx";
import { isLead } from "../features/auth/reach.ts";
import type { Role, Session } from "../features/auth/session.ts";
import { SignupsPage } from "../features/auth/SignupsPage.tsx";
import { trialCode, type TrialRole } from "../features/auth/trial.ts";
import { HomePage } from "../features/dashboard/HomePage.tsx";
import { createMonitoringApi, type MonitoringApi } from "../features/monitoring/api.ts";
import { HistoryPage } from "../features/monitoring/HistoryPage.tsx";
import { LlmLogsPage } from "../features/monitoring/LlmLogsPage.tsx";
import { ReportHistory } from "../features/monitoring/ReportHistory.tsx";
import { createReportsApi, type ReportsApi } from "../shared/reports/api.ts";



import { LearnersPage } from "../features/support/LearnersPage.tsx";
import { type Load, type Loaded, useLoad } from "../shared/http/useLoad.ts";
import { LoadFailure, LoadingLine } from "../shared/ui/LoadFailure.tsx";
import { ScreenNotice } from "../shared/ui/ScreenNotice.tsx";
import { Tabs } from "../shared/ui/Tabs.tsx";
import { claimEntry, isForeignEntry } from "./history.ts";
import { returnPath } from "./next.ts";
import {
  allowed,
  APPROVALS,
  firstPath,
  HISTORY,
  HOME,
  menus,
  movedPath,
  REPORTS,
  type Screen,
  screenAt,
  SIGNUPS,
} from "./screens.ts";
import { request, sessions, unsaved, useSessionState } from "./services.ts";

const ROLE_NAMES: Record<Role, string> = {
  REQUESTER: "교육자",
  APPROVER: "교육 관리자",
  ADMIN: "시스템 관리자",
};

function FirstLink({ role }: { role: Role }) {
  return (
    <Link to={firstPath(role)} className="text-link">
      {role === "ADMIN" ? "지난 기록으로 가기" : "홈으로 가기"}
    </Link>
  );
}

/** 보고 담당인지. 교육자가 아니면 묻지 않는다. 알 때까지 설정을 보이지 않는다. */
function useLead(session: Session | null): { lead: Loaded<boolean>; reload: () => void } {
  const actorId = session?.role === "REQUESTER" ? session.actorId : null;
  const orgId = session?.orgId ?? null;
  const load = useMemo<Load<boolean> | null>(
    () => (actorId === null || orgId === null ? null : (signal) => isLead(request, orgId, actorId, signal)),
    [actorId, orgId],
  );
  const { state, reload } = useLoad(load);
  return { lead: load === null ? NOT_ASKED : state, reload };
}
const NOT_ASKED = { status: "ok", data: false } as const;

interface MenuProps {
  session: Session;
  current: Screen | undefined;
  lead: Loaded<boolean>;
  reloadLead: () => void;
  /** 메뉴 끝의 자료 기준. */
  children: ReactNode;
}

const OTHER: Partial<Record<Role, { role: TrialRole; label: string }>> = {
  REQUESTER: { role: "APPROVER", label: "교육 관리자로 바꾸기" },
  APPROVER: { role: "REQUESTER", label: "교육자로 바꾸기" },
};

/** 체험에서 역할을 바꾼다. 바꾸면 쓰던 글이 지워지므로 저장하기 전에는 막는다. */
function TrialSwitch({ role }: { role: Role }) {
  const navigate = useNavigate();
  const [state, setState] = useState<"ready" | "changing" | "failed">("ready");
  const code = trialCode();
  const other = OTHER[role];
  const writing = useSyncExternalStore(unsaved.subscribe, unsaved.getAll).size > 0;
  if (code === null || other === undefined) return null;
  return (
    <div>
      <button
        type="button"
        className="btn w-full justify-center px-2!"
        disabled={state === "changing" || writing}
        onClick={() => {
          setState("changing");
          sessions.enterTrial(code, other.role).then(
            () => {
              setState("ready");
              void navigate(HOME, { replace: true });
            },
            () => {
              setState("failed");
            },
          );
        }}
      >
        {other.label}
      </button>
      {writing && <p className="mt-1 text-meta text-text-2">쓰던 글을 저장하면 바꿀 수 있어요.</p>}
      {state === "failed" && (
        <p role="alert" className="mt-1 text-meta">
          바꾸지 못했어요. 잠시 뒤 다시 눌러 주세요.
        </p>
      )}
    </div>
  );
}

function Menu({ session, current, lead, reloadLead, children }: MenuProps) {
  const navigate = useNavigate();
  const { pathname } = useLocation();

  function selectOrg(orgId: string) {
    // 주소의 배치·강좌 ID는 이전 기관 것이라 새 기관 요청에 싣지 않는다.
    void navigate(pathname, { replace: true });
    sessions.selectOrg(orgId);
  }

  return (
    <nav
      aria-label="주 메뉴"
      className="flex flex-wrap items-center gap-0.5 border-b border-line px-4 py-5 nav:min-h-dvh nav:w-58 nav:shrink-0 nav:flex-col nav:flex-nowrap nav:items-stretch nav:border-r nav:border-b-0"
    >
      <p className="mr-3 font-num text-logo nav:mr-0 font-semibold tracking-krb">EduPulse</p>
      <div className="flex min-w-[calc(100%-7rem)] flex-1 flex-col gap-1.5 text-meta text-text-2 nav:mb-5 nav:min-w-0 nav:flex-none">
        {session.role === "ADMIN" ? (
          <>
            <p>{ROLE_NAMES.ADMIN}</p>
            <OrgPicker orgId={session.orgId} request={request} onSelect={selectOrg} />
            <p role="status" className="sr-only">
              {session.orgId && `지금 보는 기관: ${session.orgId}`}
            </p>
          </>
        ) : (
          <p>{ROLE_NAMES[session.role]}</p>
        )}
      </div>
      {menus.map(({ label, screens }) => {
        const first = screens.find((screen) => allowed(screen, session.role, lead.status === "ok" && lead.data));
        if (first === undefined) return null;
        return (
          <Link
            key={label}
            to={first.path}
            className="menu-link"
            aria-current={current !== undefined && screens.includes(current) ? "page" : undefined}
          >
            {label}
          </Link>
        );
      })}
      {lead.status === "failed" && (
        <button type="button" className="menu-link underline" onClick={reloadLead}>
          메뉴 다시 불러오기
        </button>
      )}
      <div className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 nav:mt-auto nav:flex-col nav:flex-nowrap nav:items-stretch nav:gap-3">
        {children}
        <TrialSwitch role={session.role} />
        <button type="button" className="menu-link text-text-2" onClick={sessions.signOut}>
          로그아웃
        </button>
      </div>
    </nav>
  );
}

/** 고른 기관의 API 묶음. */
interface Apis {
  analytics: AnalyticsApi;
  reports: ReportsApi;
  delivery: DeliveryApi;
  monitoring: MonitoringApi;
}

function createApis(orgId: string, whole: boolean): Apis {
  return {
    analytics: createAnalyticsApi(request, orgId, whole),
    reports: createReportsApi(request, orgId),
    delivery: createDeliveryApi(request, orgId),
    monitoring: createMonitoringApi(request, orgId),
  };
}

interface ContentProps {
  session: Session;
  screen: Screen | undefined;
  apis: Apis | null;
  lead: Loaded<boolean>;
  reloadLead: () => void;
  /** 상세로 연 리포트. 목록이면 null이다. */
  reportId: string | null;
  onSucceeded: () => void;
}

function Content({ session, screen, apis, lead, reloadLead, reportId, onSucceeded }: ContentProps) {
  if (!screen) {
    return (
      <ScreenNotice title="없는 주소예요">
        <p>주소가 바뀌었거나 잘못 입력됐어요.</p>
        <FirstLink role={session.role} />
      </ScreenNotice>
    );
  }
  const known = lead.status === "ok";
  if (!known && allowed(screen, session.role, true) && (lead.status === "loading" || screen.leadOnly)) {
    return (
      <ScreenNotice title={screen.title ?? screen.label}>
        {lead.status === "loading" ? <LoadingLine /> : <LoadFailure error={lead.error} onRetry={reloadLead} />}
      </ScreenNotice>
    );
  }
  if (!allowed(screen, session.role, known && lead.data)) {
    return (
      <ScreenNotice title={screen.title ?? screen.label}>
        <p>이 화면을 볼 권한이 없어요.</p>
        <FirstLink role={session.role} />
      </ScreenNotice>
    );
  }
  if (screen.path === SIGNUPS) return <SignupsPage request={request} />;
  if (apis === null) {
    return (
      <ScreenNotice title={screen.title ?? screen.label}>
        <p>기관을 선택해 주세요. 메뉴 위 ‘기관 선택’에서 고를 수 있어요.</p>
      </ScreenNotice>
    );
  }
  const { analytics: api, reports, delivery, monitoring } = apis;
  if (reportId !== null) {
    return (
      <ReportDetail
        key={reportId}
        api={reports}
        session={session}
        unsaved={unsaved}
        reportId={reportId}
        path={screen.path}
        back={screen.path === REPORTS ? "보고서 목록" : "승인할 보고서 목록"}
        slot={(report, onRefresh, loads) => (
          <>
            <DeliveryContext value={{ api: delivery, ...loads, session, unsaved }}>
              <DeliveryPanel report={report} onRefresh={onRefresh} />
            </DeliveryContext>
            <ReportHistory api={monitoring} report={report} />
          </>
        )}
      />
    );
  }
  switch (screen.path) {
    case HOME:
      return <HomePage api={api} role={session.role} />;
    case "/learners":
      return <LearnersPage api={reports} analytics={api} role={session.role} />;
    case "/courses":
      return <CoursesPage api={api} role={session.role} />;
    case "/settings/imports":
      return <ImportsPage api={api} onSucceeded={onSucceeded} />;
    case "/settings/quality":
      return <QualityPage api={api} role={session.role} />;
    case REPORTS:
      return <ReportsPage api={reports} analytics={api} requester={session.role === "REQUESTER"} />;
    case APPROVALS:
      return <ApprovalsPage api={reports} session={session} unsaved={unsaved} />;
    case HISTORY:
      return <HistoryPage api={monitoring} role={session.role} />;
    case "/llm-logs":
      return <LlmLogsPage api={monitoring} />;
    default:
      return (
        <ScreenNotice title={screen.title ?? screen.label}>
          <p>아직 준비 중인 화면이에요.</p>
        </ScreenNotice>
      );
  }
}

/** 로그인해야 보이는 모든 주소의 틀. 로그인·역할·기관을 차례로 확인한 뒤에만 화면을 만든다. */
export function Shell() {
  const { session, ended } = useSessionState();
  const { pathname, search, hash, key } = useLocation();
  const moved = useNavigationType();
  const main = useRef<HTMLElement>(null);
  const signedIn = session !== null;
  const orgId = session?.orgId ?? null;
  const { lead, reload: reloadLead } = useLead(session);
  // 배정을 확인하지 못하면 배정 강의만 있는 교육자처럼 홈의 기준을 쓴다. 누구에게나 허용된 길이다.
  const whole = session?.role !== "REQUESTER" || (lead.status === "ok" && lead.data);
  const settled = lead.status !== "loading";
  const apis = useMemo(() => (orgId === null ? null : createApis(orgId, whole)), [orgId, whole]);
  const screen = screenAt(pathname);
  // 이력의 reportId는 조회 조건이라 상세로 열지 않는다.
  const opens = screen?.path === REPORTS || screen?.path === APPROVALS;
  const reportId = opens ? new URLSearchParams(search).get("reportId") : null;
  // 적재가 끝날 때마다 올려 메뉴의 자료 기준을 새로 읽는다.
  const [revision, setRevision] = useState(0);
  const onSucceeded = useCallback(() => {
    setRevision((current) => current + 1);
  }, []);

  const foreign = moved === NavigationType.Pop && search !== "" && isForeignEntry(orgId);
  useEffect(() => {
    if (orgId !== null && !foreign) claimEntry(key, orgId);
  }, [key, orgId, foreign]);

  useEffect(() => {
    if (!signedIn || foreign) return;
    // 주소가 화면 안의 자리(#new)를 가리키면 그 제목으로 옮긴다.
    const target = hash === "" ? null : document.getElementById(hash.slice(1));
    (target ?? main.current?.querySelector("h1"))?.focus();
  }, [pathname, reportId, hash, signedIn, foreign, settled]);

  if (session === null) {
    // 체험 중이면 비밀번호 없이 다시 들어올 수 있는 첫 화면으로 간다.
    if (trialCode() !== null) return <Navigate to="/start" replace />;
    const next = `/login?next=${encodeURIComponent(returnPath(pathname, search))}`;
    return <Navigate to={ended === "signed-out" ? "/login" : next} replace />;
  }
  if (foreign) return <Navigate to={pathname} replace />;
  const replaced = movedPath(pathname, search, session.role);
  if (replaced !== null) return <Navigate to={replaced + hash} replace />;
  if (screen && pathname !== screen.path) {
    // 끝의 "/"를 떼어 화면 하나에 주소를 하나만 둔다.
    return <Navigate to={screen.path + search} replace />;
  }
  const batchId = new URLSearchParams(search).get("batchId");
  const group = menus.find(({ screens }) => screen !== undefined && screens.includes(screen));
  // 상세는 "목록으로"가 돌아가는 길이라 탭을 겹쳐 두지 않는다.
  const tabs =
    reportId === null && screen !== undefined && allowed(screen, session.role, whole)
      ? (group?.screens.filter((each) => allowed(each, session.role, whole)) ?? [])
      : [];
  return (
    <div className="flex flex-col nav:flex-row">
      <Menu session={session} current={screen} lead={lead} reloadLead={reloadLead}>
        {apis && settled && <DataBasis key={`${session.generation}:${pathname}:${revision}`} api={apis.analytics} batchId={batchId} />}
      </Menu>
      {/* 세대가 바뀌면 화면을 새로 만들어 이전 기관의 상태를 남기지 않는다. */}
      <main ref={main} key={session.generation} className="min-w-0 grow px-4 pt-6 pb-10 nav:px-10">
        {tabs.length > 1 && <Tabs tabs={tabs} current={screen?.path ?? ""} />}
        <Content
          lead={lead}
          reloadLead={reloadLead}
          session={session}
          screen={screen}
          apis={apis}
          reportId={reportId}
          onSucceeded={onSucceeded}
        />
      </main>
    </div>
  );
}
