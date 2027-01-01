import { useCallback, useEffect, useRef, useState } from "react";
import type { Request } from "../../shared/http/client.ts";
import { ApiError, describeFailure } from "../../shared/http/errors.ts";
import { type Load, useLoad } from "../../shared/http/useLoad.ts";
import { LoadFailure, LoadingLine } from "../../shared/ui/LoadFailure.tsx";
import { ScreenTitle } from "../../shared/ui/ScreenTitle.tsx";
import { ConfirmDialog, type Question } from "../../shared/ui/ConfirmDialog.tsx";
import { decide, loadWaiting, STAFF_NAMES, type Waiting } from "./signup.ts";

type Action = "approve" | "reject";

/** 승인하면 그 사람이 할 수 있게 되는 일. */
const GRANTS: Record<Waiting["role"], string> = {
  REQUESTER: "승인하면 오늘부터 이 기관 전체의 자료를 보고 올리는 보고 담당이 돼요.",
  APPROVER: "승인하면 이 기관의 보고서를 승인하고 보낼 수 있어요. 강의 배정은 만들지 않아요.",
};

const summary = ({ orgId, role }: Waiting) => `기관 ${orgId} · ${STAFF_NAMES[role]}`;

function questionFor({ action, item }: { action: Action; item: Waiting }): Question {
  const target = `${item.email}\n${summary(item)}`;
  return action === "approve"
    ? { title: "승인할까요?", target, result: GRANTS[item.role], verb: "승인" }
    : { title: "거절할까요?", target, result: "신청이 지워지고 되돌릴 수 없어요. 같은 이메일로 다시 신청할 수 있어요.", verb: "거절" };
}

/** 가입 신청 승인(M 전용). 기관을 고르지 않아도 열린다. */
export function SignupsPage({ request }: { request: Request }) {
  const load = useCallback<Load<Waiting[]>>((signal) => loadWaiting(request, signal), [request]);
  const { state, reload } = useLoad(load);
  const [asking, setAsking] = useState<{ action: Action; item: Waiting } | null>(null);
  const [sending, setSending] = useState(false);
  const [outcome, setOutcome] = useState<{ text: string; failed: boolean } | null>(null);
  const line = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    if (outcome !== null) line.current?.focus();
  }, [outcome]);

  async function run({ action, item }: { action: Action; item: Waiting }) {
    if (sending) return;
    setSending(true);
    try {
      await decide(request, item.id, action);
      setOutcome({ text: `${item.email} 신청을 ${action === "approve" ? "승인했어요" : "거절했어요"}.`, failed: false });
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") return;
      const gone = error instanceof ApiError && error.status === 404;
      setOutcome({ text: gone ? "이미 처리한 신청이에요." : describeFailure(error).message, failed: true });
    } finally {
      setSending(false);
      setAsking(null);
    }
    reload();
  }

  return (
    <>
      <ScreenTitle name="가입 신청" />
      <p className="mt-1.5 text-meta text-text-2">승인하면 신청한 기관과 역할로 로그인할 수 있어요</p>
      {outcome && (
        <p
          ref={line}
          tabIndex={-1}
          role={outcome.failed ? "alert" : "status"}
          className="mt-5 rounded-xs border border-line bg-tile p-2.5 text-lead"
        >
          {outcome.text}
        </p>
      )}
      {state.status === "loading" && <LoadingLine />}
      {state.status === "failed" && <LoadFailure error={state.error} onRetry={reload} />}
      {state.status === "ok" && state.data.length === 0 && (
        <p className="mt-5 text-lead">기다리는 신청이 없어요.</p>
      )}
      {state.status === "ok" && state.data.length > 0 && (
        <ul aria-label="승인을 기다리는 가입 신청" className="mt-5 border-t border-ink">
          {state.data.map((item) => (
            <li key={item.id} className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b border-line py-3">
              <div className="min-w-0 grow">
                <p className="text-lead font-medium break-all">{item.email}</p>
                <p className="text-meta text-text-2">{summary(item)}</p>
              </div>
              <div className="flex gap-1.5">
                {(["reject", "approve"] as const).map((action) => (
                  <button
                    key={action}
                    type="button"
                    className={action === "approve" ? "btn primary" : "btn"}
                    onClick={() => {
                      setAsking({ action, item });
                    }}
                  >
                    <span className="sr-only">{`${item.email} `}</span>
                    {action === "approve" ? "승인" : "거절"}
                  </button>
                ))}
              </div>
            </li>
          ))}
        </ul>
      )}
      {asking && (
        <ConfirmDialog
          question={questionFor(asking)}
          sending={sending}
          onConfirm={() => {
            void run(asking);
          }}
          onClose={() => {
            setAsking(null);
          }}
        />
      )}
    </>
  );
}
