import { useEffect, useId, useRef, useState } from "react";
import { ApiError, describeFailure } from "../../shared/http/errors.ts";
import { lengthOf, moment } from "../../shared/format.ts";
import type { Session } from "../auth/session.ts";
import type { Change, Report } from "../../shared/reports/api.ts";
import { ConfirmDialog, type Question } from "../../shared/ui/ConfirmDialog.tsx";
import { kindName } from "../../shared/reports/format.ts";
import { evidenceKey, type UnsavedStore, useUnsaved } from "../../shared/unsaved.ts";
import { recipientChanged } from "../../shared/reports/useRecipient.ts";
import { useSend } from "../../shared/http/useSend.ts";
import type { Attempt, Delivery, Verdict } from "./api.ts";
import { useDeliveryServices } from "./context.ts";
import { moving, useDelivery } from "./useDelivery.ts";

const MAX_ATTEMPTS = 3;
const MAX_EVIDENCE = 128;
/** 연습 접수만 쓰는 앞머리. 서버도 거절한다. */
const PRACTICE_PREFIX = "practice-";

const STATES: Record<Delivery["state"], string> = {
  QUEUED: "곧 보내요.",
  SENDING: "보내는 중이에요.",
  ACCEPTED: "보냈어요. 받는 사람이 읽었는지는 알 수 없어요.",
  FAILED: "보내지 못했어요. 받는 곳에 도착하지 않았어요.",
  UNKNOWN: "도착했는지 알 수 없어요. 두 번 가지 않도록 자동으로 다시 보내지 않아요.",
};
const OUTCOMES: Record<Attempt["outcome"], string> = {
  SENDING: "보내는 중",
  ACCEPTED: "보냄",
  FAILED: "보내지 못함",
  UNKNOWN: "도착 확인 필요",
};
/** 보내기 직전에 안내할 까닭이 사라져 막은 이유. */
const STOPPED = new Map([
  ["SUPPORT_COMPLETED", "그 사이 강의를 끝까지 들어서 보내지 않았어요."],
  ["SUPPORT_ENDED", "그 사이 수강이 끝났거나 쉬게 되어서 보내지 않았어요."],
  ["SUPPORT_RETURNED", "그 사이 다시 학습해서 보내지 않았어요."],
  ["ADAPTER_NOT_CONFIGURED", "아직 이메일이나 슬랙이 연결되지 않았어요. 담당자에게 문의해 주세요."],
]);
const VERDICTS = {
  ACCEPTED: {
    label: "도착했어요",
    title: "도착한 것으로 기록할까요?",
    result: "보내기가 끝난 것으로 기록돼요. 되돌릴 수 없어요.",
    verb: "도착 확인",
    done: "도착한 것으로 기록했어요",
  },
  FAILED: {
    label: "도착하지 않았어요",
    title: "도착하지 않은 것으로 기록할까요?",
    result: "교육 관리자가 다시 보낼 수 있게 돼요. 실제로 도착했다면 두 번 갈 수 있어요.",
    verb: "도착하지 않음",
    done: "도착하지 않은 것으로 기록했어요",
  },
};

/** 시도를 다 쓴 발송의 안내. */
const NO_MORE = "세 번 모두 시도해서 더 보낼 수 없어요.";

/** 이 버전에서 적은 증빙. 다른 버전에서 적은 것은 앞선 시도의 번호라 쓰지 않는다. */
function useEvidence(unsaved: UnsavedStore, { reportId, version }: Report): string {
  const entry = useUnsaved(unsaved, evidenceKey(reportId));
  return entry?.base === version ? entry.text : "";
}

/** 다른 역할이 해야 하는 다음 일. */
function nextTurn(delivery: Delivery, role: Session["role"]): string {
  const tries = delivery.attempts.length;
  if (delivery.state === "FAILED" && role !== "APPROVER") {
    return tries < MAX_ATTEMPTS ? "교육 관리자가 다시 보낼 수 있어요." : NO_MORE;
  }
  if (delivery.state === "UNKNOWN" && role !== "ADMIN") return "시스템 관리자가 도착했는지 확인해야 해요.";
  return "";
}

function Status({ delivery, role }: { delivery: Delivery; role: Session["role"] }) {
  // 진행 중이거나 사람이 확인해야 하면 남색이다(DESIGN §7).
  const watched = moving(delivery) || delivery.state === "UNKNOWN";
  return (
    <div className={`rounded-xs border p-2.5 ${watched ? "border-accent" : "border-ink"}`}>
      <p role="status" className="font-kr text-ui font-medium">
        {`${delivery.practice && delivery.state === "ACCEPTED" ? "보낸 것으로 처리했어요. 연습용이라 실제로 보내지는 않았어요." : STATES[delivery.state]} ${nextTurn(delivery, role)}`}
      </p>
      {delivery.attempts.length > 0 && (
        <ol aria-label="보낸 기록" className="mt-2 border-t border-line text-meta">
          {delivery.attempts.map((attempt) => (
            <li key={attempt.attemptNo} className="flex flex-wrap justify-between gap-x-3 border-b border-line py-1.5">
              <span>{`${attempt.attemptNo}번째 · ${OUTCOMES[attempt.outcome]}`}</span>
              <span className="text-text-2">{moment(attempt.startedAt)}</span>
              {attempt.errorCode !== null && (
                <span className="w-full text-label text-text-2">{STOPPED.get(attempt.errorCode) ?? (attempt.outcome === "UNKNOWN" ? "답을 받지 못했어요." : "받는 곳에서 받지 않았어요.")}</span>
              )}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

interface EvidenceProps {
  /** 고른 판정. */
  label: string;
  report: Report;
  unsaved: UnsavedStore;
  sending: boolean;
  onSubmit: () => void;
}

/** 제공자 이력에서 찾은 번호. 저장 전 값은 화면을 떠나도 남는다. */
function EvidenceForm({ label, report, unsaved, sending, onSubmit }: EvidenceProps) {
  const text = useEvidence(unsaved, report);
  const input = useRef<HTMLInputElement>(null);
  const id = useId();
  const length = lengthOf(text.trim());
  const long = length > MAX_EVIDENCE;
  const reserved = text.trim().startsWith(PRACTICE_PREFIX);
  useEffect(() => {
    input.current?.focus();
  }, []);
  return (
    <form
      className="flex flex-col gap-1.5"
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit();
      }}
    >
      <label htmlFor={id} className="flex justify-between gap-3 text-label text-text-2">
        <span>{`${label} · 확인 번호를 적어 주세요`}</span>
        <span id={`${id}-count`} className={long ? "text-accent" : ""}>{`${length} / ${MAX_EVIDENCE}`}</span>
      </label>
      <input
        id={id}
        ref={input}
        autoComplete="off"
        className="h-9 rounded-xs border border-ink bg-white px-2 text-body pointer-coarse:min-h-11"
        value={text}
        aria-invalid={long || reserved}
        aria-describedby={`${id}-count ${id}-hint`}
        onChange={(event) => {
          const next = event.target.value;
          unsaved.set(evidenceKey(report.reportId), next === "" ? null : { base: report.version, text: next });
        }}
      />
      <p id={`${id}-hint`} className="text-meta text-text-2">
        {reserved
          ? `${PRACTICE_PREFIX}로 시작하는 번호는 연습 기록이라 쓸 수 없어요.`
          : "이메일이나 슬랙의 보낸 기록에 있는 번호예요. 이름이나 연락처는 적지 마세요."}
      </p>
      <button type="submit" className="btn primary self-end" disabled={length === 0 || long || reserved || sending}>
        결과 기록하기
      </button>
    </form>
  );
}

type Ask = "send" | "retry" | "reconcile";

interface Props {
  report: Report;
  /** 최신 리포트를 다시 받는다. */
  onRefresh: () => void;
}

/** 승인본의 발송·재시도·대사와 그 결과. 상태와 역할에 맞는 행동 하나만 보인다. */
export function DeliveryPanel({ report, onRefresh }: Props) {
  const { api, recipients, refreshFailed, session, unsaved } = useDeliveryServices();
  const { reportId, version, status, deliveryId } = report;
  /** 내 요청으로 바뀐 버전. 그 버전의 리포트를 받기 전에는 행동을 막는다. */
  const [changedTo, setChangedTo] = useState(0);
  const { delivery, ready, stopped, error, resume } = useDelivery(api, report, changedTo, onRefresh);
  const { state: recipient } = recipients;
  const written = useUnsaved(unsaved, evidenceKey(reportId));
  const evidence = useEvidence(unsaved, report).trim();
  const [asking, setAsking] = useState<Ask | null>(null);
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const { sending, send } = useSend();
  const outcome = useRef<HTMLParagraphElement>(null);
  const alert = useRef<HTMLParagraphElement>(null);
  const panel = useRef<HTMLElement>(null);
  const id = useId();

  useEffect(() => {
    // 누른 버튼이 사라지므로 결과 문장으로 초점을 옮긴다.
    if (done !== null) outcome.current?.focus();
  }, [done]);

  useEffect(() => {
    // 누른 버튼은 사라지거나 창이 닫힐 때 비활성이라 초점을 돌려받지 못한다.
    if (problem !== null) alert.current?.focus();
  }, [problem]);

  const useless = written !== null && ready && (delivery?.state !== "UNKNOWN" || written.base !== version);
  useEffect(() => {
    // 결과가 정해졌거나 다른 시도로 넘어갔으면 적어 둔 증빙은 쓸 곳이 없다.
    if (useless) unsaved.set(evidenceKey(reportId), null);
  }, [useless, unsaved, reportId]);

  const { role } = session;
  const approver = role === "APPROVER";
  const early = status === "DRAFT" || status === "PENDING";
  const sendable = approver && deliveryId === null && (early || status === "APPROVED");
  const retryable = approver && delivery?.state === "FAILED";
  const reconcilable = role === "ADMIN" && delivery?.state === "UNKNOWN";
  if (deliveryId === null && !sendable && status !== "APPROVED") return null;

  const tries = delivery?.attempts.length ?? 0;
  const exhausted = tries >= MAX_ATTEMPTS;
  const checking = refreshFailed ? "최신 내용을 받지 못해 지금 상태를 알 수 없어요." : "최신 상태를 확인하고 있어요.";
  function reasonBlocked(): string {
    if (early) return "승인한 뒤에 보낼 수 있어요.";
    if (version < changedTo) return checking;
    if (deliveryId !== null && !ready) return stopped ? "" : checking;
    if (retryable && exhausted) return NO_MORE;
    if (reconcilable) return "";
    if (recipientChanged(recipient, report)) return "받는 곳 정보가 바뀌어 보낼 수 없어요.";
    if (recipient.status === "loading") return "받는 곳을 확인하고 있어요.";
    if (recipient.status === "failed") return "받는 곳을 확인하지 못했어요.";
    return "";
  }
  const why = sendable || retryable || reconcilable ? reasonBlocked() : "";
  const blocked = why !== "" || sending || (deliveryId !== null && !ready);

  const kind = kindName(report);
  const to = recipient.status === "ok" ? (recipient.data?.maskedLabel ?? null) : null;
  const target = [kind, ...(to === null ? [] : [to])].join(" · ");
  const sent = report.practice ? "연습용이라 실제로 보내지는 않아요. 보낸 뒤의 화면만 볼 수 있어요." : "보낸 뒤에는 취소할 수 없어요.";
  function questionFor(ask: Ask): Question | null {
    if (ask === "send") return { title: "보낼까요?", target, result: sent, verb: "보내기" };
    if (ask === "retry") {
      return { title: "다시 보낼까요?", target: `${target} · 지금까지 ${tries}번 시도`, result: sent, verb: "다시 보내기" };
    }
    if (verdict === null) return null;
    const { title, verb } = VERDICTS[verdict];
    const result = verdict === "FAILED" && exhausted ? `${NO_MORE} 되돌릴 수 없어요.` : VERDICTS[verdict].result;
    return { title, target: `${kind} · 확인 번호 ${evidence}`, result, verb };
  }
  const question = asking === null ? null : questionFor(asking);

  async function request(ask: Ask): Promise<{ change: Change; text: string } | null> {
    const intent = JSON.stringify([ask, reportId, deliveryId, version, verdict, evidence]);
    if (ask === "send") {
      const change = await send(intent, (key, signal) => api.send(reportId, version, key, signal));
      return change && { change, text: "보내기 시작했어요" };
    }
    if (deliveryId === null) return null;
    if (ask === "retry") {
      const change = await send(intent, (key, signal) => api.retry(deliveryId, version, key, signal));
      return change && { change, text: "다시 보내기 시작했어요" };
    }
    if (verdict === null) return null;
    const change = await send(intent, (key, signal) =>
      api.reconcile(deliveryId, version, verdict, evidence, key, signal),
    );
    return change && { change, text: VERDICTS[verdict].done };
  }

  async function run(ask: Ask) {
    setProblem(null);
    setDone(null);
    try {
      const answer = await request(ask);
      if (answer === null) return;
      setAsking(null);
      if (ask === "reconcile") {
        setVerdict(null);
        unsaved.set(evidenceKey(reportId), null);
      }
      setDone(answer.text);
      setChangedTo(answer.change.version);
      onRefresh();
    } catch (failure) {
      setAsking(null);
      // 다른 곳에서 먼저 바뀌었거나 지금 상태에서 할 수 없다. 최신 상태를 다시 받는다.
      const stale = failure instanceof ApiError && (failure.status === 400 || failure.status === 409);
      setProblem(describeFailure(failure).message);
      if (stale) onRefresh();
    }
  }

  /** 누른 버튼이 사라지는 다시 확인. 초점은 패널에 남긴다. */
  function checkAgain(reload: () => void) {
    panel.current?.focus();
    reload();
  }

  // 권한 부족처럼 다시 해도 같은 실패에는 버튼을 두지 않는다(EP-12).
  const failure = error === null ? null : describeFailure(error);
  const needsRecipient = (retryable && !exhausted) || (sendable && !early);
  const unchecked = needsRecipient && recipient.status === "failed" ? describeFailure(recipient.error) : null;
  const describedBy = why === "" ? undefined : `${id}-why`;
  return (
    <section ref={panel} tabIndex={-1} aria-label="보내기" className="flex flex-col gap-2">
      {done !== null && (
        <p
          ref={outcome}
          data-testid="delivery-outcome"
          role="status"
          tabIndex={-1}
          className="font-kr text-lead font-medium"
        >
          {done}
        </p>
      )}
      {delivery !== null && deliveryId !== null && <Status delivery={delivery} role={role} />}
      {delivery === null && deliveryId !== null && !stopped && (
        <p role="status" className="text-meta text-text-2">
          {refreshFailed ? checking : "불러오는 중이에요."}
        </p>
      )}
      {stopped && (
        <div className="flex flex-col items-start gap-1.5 text-meta">
          {failure === null ? (
            <p>시간이 걸리고 있어요. 화면을 떠나도 계속 보내요.</p>
          ) : (
            <p role="alert">{failure.message}</p>
          )}
          {failure?.retryable !== false && (
            <button
              type="button"
              className="btn"
              onClick={() => {
                checkAgain(resume);
              }}
            >
              다시 확인
            </button>
          )}
        </div>
      )}
      {deliveryId === null && !sendable && (
        <p className="text-meta text-text-2">교육 관리자가 아직 보내지 않았어요.</p>
      )}
      {sendable && (
        <button
          type="button"
          className={early ? "act" : "act primary"}
          disabled={blocked}
          aria-describedby={describedBy}
          onClick={() => {
            setAsking("send");
          }}
        >
          보내기 {early && <small>승인한 뒤에</small>}
        </button>
      )}
      {retryable && (
        <button
          type="button"
          className="act primary"
          disabled={blocked}
          aria-describedby={describedBy}
          onClick={() => {
            setAsking("retry");
          }}
        >
          다시 보내기 <small>{`${MAX_ATTEMPTS - tries}번 남음`}</small>
        </button>
      )}
      {reconcilable &&
        (["ACCEPTED", "FAILED"] as const).map((choice) => (
          <button
            key={choice}
            type="button"
            className="act"
            disabled={blocked}
            aria-describedby={describedBy}
            aria-expanded={verdict === choice}
            onClick={() => {
              setVerdict(verdict === choice ? null : choice);
            }}
          >
            {VERDICTS[choice].label} <small>확인 번호가 필요해요</small>
          </button>
        ))}
      {why !== "" && (
        <p id={`${id}-why`} className="text-meta text-text-2">
          {why}
        </p>
      )}
      {unchecked?.retryable === false && <p className="text-meta text-text-2">{unchecked.message}</p>}
      {unchecked?.retryable && (
        <button
          type="button"
          className="btn self-start"
          onClick={() => {
            checkAgain(recipients.reload);
          }}
        >
          받는 곳 다시 확인
        </button>
      )}
      {reconcilable && verdict !== null && (
        <EvidenceForm
          key={verdict}
          label={VERDICTS[verdict].verb}
          report={report}
          unsaved={unsaved}
          sending={blocked}
          onSubmit={() => {
            setAsking("reconcile");
          }}
        />
      )}
      {problem !== null && (
        <p ref={alert} role="alert" tabIndex={-1} className="text-body text-accent">
          {problem}
        </p>
      )}
      {asking !== null && question !== null && (
        <ConfirmDialog
          question={question}
          sending={sending}
          onConfirm={() => void run(asking)}
          onClose={() => {
            setAsking(null);
          }}
        />
      )}
    </section>
  );
}
