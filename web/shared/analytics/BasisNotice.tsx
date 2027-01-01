import type { ReactNode } from "react";
import { Link, useLocation } from "react-router";
import { ApiError, describeFailure } from "../../shared/http/errors.ts";
import { LoadFailure, LoadingLine } from "../../shared/ui/LoadFailure.tsx";
import type { Role } from "../../features/auth/session.ts";
import type { Analysis } from "./useAnalysis.ts";

const linkStyle = "inline-flex min-h-7 items-center underline pointer-coarse:min-h-11";

function Notice({ children }: { children: ReactNode }) {
  return <div className="mt-6 flex flex-col items-start gap-3 text-lead">{children}</div>;
}

interface Props {
  analysis: Analysis;
  role: Role;
  /** 주를 골라야 하는 화면인가. 품질은 배치만 본다. */
  weekly: boolean;
}

/** 배치나 주를 정하지 못한 이유와 다음 행동. 정해졌으면 아무것도 그리지 않는다. */
export function BasisNotice({ analysis, role, weekly }: Props) {
  const { pathname } = useLocation();
  const { state, reload, weeks, week, linkTo } = analysis;
  if (state.status === "loading") return <LoadingLine />;
  if (state.status === "failed") {
    const { message, retryable } = describeFailure(state.error);
    if (retryable) return <LoadFailure error={state.error} onRetry={reload} />;
    return (
      <Notice>
        <p role="alert">{message}</p>
        {state.error instanceof ApiError && state.error.status !== 403 && (
          <Link to={pathname} className={linkStyle}>
            가장 최근 자료로 보기
          </Link>
        )}
      </Notice>
    );
  }
  if (state.data === null) {
    return (
      <Notice>
        <p>아직 받아온 학습 자료가 없어요. 자료가 들어오면 여기에 보여요.</p>
        {role === "REQUESTER" && analysis.whole && (
          <Link to="/settings/imports" className={linkStyle}>
            받아온 자료 보기
          </Link>
        )}
      </Notice>
    );
  }
  if (!weekly || week !== null) return null;
  if (weeks.length === 0) {
    return (
      <Notice>
        <p>이 자료에는 월요일부터 일요일까지 다 채워진 주가 없어요.</p>
      </Notice>
    );
  }
  const latest = new URLSearchParams(linkTo("").slice(1));
  return (
    <Notice>
      <p role="alert">{describeFailure(new ApiError(422, "INCOMPLETE_WEEK")).message}</p>
      <Link to={{ pathname, search: latest.toString() }} className={linkStyle}>
        볼 수 있는 가장 최근 주로 가기
      </Link>
    </Notice>
  );
}
