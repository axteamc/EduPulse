import type { ComponentType, ReactNode } from "react";
import type { Role, Session } from "../features/auth/session.ts";
import type { AnalyticsApi } from "../shared/analytics/api.ts";
import type { Report, ReportsApi } from "../shared/reports/api.ts";
import type { RecipientLoad } from "../shared/reports/useRecipient.ts";
import type { UnsavedStore } from "../shared/unsaved.ts";
import { ScreenNotice } from "../shared/ui/ScreenNotice.tsx";

type AnalysisPage = { api: AnalyticsApi; role: Role };
type Review = { api: ReportsApi; session: Session; unsaved: UnsavedStore };
type Loads = { recipients: RecipientLoad; refreshFailed: boolean };
export interface Pages {
  CoursesPage: ComponentType<AnalysisPage>;
  QualityPage: ComponentType<AnalysisPage>;
  ImportsPage: ComponentType<{ api: AnalyticsApi; onSucceeded: () => void }>;
  ReportsPage: ComponentType<{ api: ReportsApi; analytics: AnalyticsApi; requester: boolean }>;
  ApprovalsPage: ComponentType<Review>;
  ReportDetail: ComponentType<Review & {
    path: string;
    back: string;
    reportId: string;
    slot: (report: Report, onRefresh: () => void, loads: Loads) => ReactNode;
  }>;
}

function Pending() {
  return <ScreenNotice title="준비 중인 화면"><p>아직 연결되지 않은 화면이에요.</p></ScreenNotice>;
}

// 담당자는 자기 폴더의 pages.ts에서 완성한 화면만 이름으로 내보낸다.
const entries = import.meta.glob<Partial<Pages>>(
  ["../features/analytics/pages.ts", "../features/reports/pages.ts"], { eager: true },
);
const a = entries["../features/analytics/pages.ts"];
const b = entries["../features/reports/pages.ts"];
export const { CoursesPage = Pending, QualityPage = Pending, ImportsPage = Pending } = a ?? {};
export const { ReportsPage = Pending, ApprovalsPage = Pending, ReportDetail = Pending } = b ?? {};
