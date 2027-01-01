"""C1.2 전송 워커와 장애 격리.

SKIP LOCKED 60초 임대 선점 커밋 → 전송 직전 재확인 → DB 잠금 밖 어댑터 호출 →
보고서·발송·시도 순 재잠금 후 현재 시도에만 결과 반영. 임대 만료 시 자동 재전송 금지.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import hmac
import logging
import re
from typing import Literal
from uuid import UUID

from app import clock
from app.db import read, transaction
from core import append_audit
from core.ports import approval_digest
from sqlalchemy import Connection, text

from .adapters import (
    DeliveryAdapter,
    DeliveryPayload,
    DeliveryRejectedError,
    DeliveryState,
    default_adapters,
)
from .message import render_message
from .support import stopped

log = logging.getLogger(__name__)

LEASE_SECONDS = 60

CLAIM_DELIVERY = text(
    """WITH q AS MATERIALIZED (
        SELECT org_id, id FROM deliveries
        WHERE state='QUEUED'
        ORDER BY created_at ASC, id ASC
        FOR UPDATE SKIP LOCKED
        LIMIT 1
    )
    UPDATE deliveries d
    SET state='SENDING', lease_until=:lease_until, error_code=NULL
    FROM q
    WHERE d.org_id=q.org_id AND d.id=q.id AND d.state='QUEUED'
    RETURNING d.org_id, d.id, d.report_id, d.approval_hash, d.lease_until"""
)
NEXT_ATTEMPT_NO = text(
    """SELECT COALESCE(MAX(attempt_no), 0) + 1
    FROM delivery_attempts
    WHERE org_id=:org AND delivery_id=:delivery_id"""
)
INSERT_ATTEMPT = text(
    """INSERT INTO delivery_attempts
    (org_id, delivery_id, attempt_no, started_at, ended_at, outcome, error_code, provider_ref)
    VALUES (:org, :delivery_id, :attempt_no, :started_at, NULL, 'SENDING', NULL, NULL)"""
)
READ_DELIVERY = text(
    """SELECT state, approval_hash, lease_until
    FROM deliveries WHERE org_id=:org AND id=:delivery_id"""
)
READ_ATTEMPT = text(
    """SELECT outcome FROM delivery_attempts
    WHERE org_id=:org AND delivery_id=:delivery_id AND attempt_no=:attempt_no"""
)
READ_ORG_ACTIVE = text("SELECT active FROM organizations WHERE id=:org")
READ_REPORT = text(
    """SELECT id, generation_id, recipient_id, recipient_version, status, body, approval_hash
    FROM reports WHERE org_id=:org AND id=:report_id"""
)
READ_FACTS = text("SELECT facts FROM generations WHERE org_id=:org AND id=:gen_id")
READ_RECIPIENT = text(
    """SELECT id, version, user_id, channel, secret_ref, active, consent_at, revoked_at
    FROM recipients WHERE org_id=:org AND id=:recipient_id"""
)
LOCK_REPORT = text(
    "SELECT id, status, version, body FROM reports WHERE org_id=:org AND id=:report_id FOR UPDATE"
)
LOCK_DELIVERY = text(
    "SELECT id, state, lease_until FROM deliveries WHERE org_id=:org AND id=:delivery_id FOR UPDATE"
)
LOCK_ATTEMPT = text(
    """SELECT attempt_no, outcome
    FROM delivery_attempts
    WHERE org_id=:org AND delivery_id=:delivery_id AND attempt_no=:attempt_no
    FOR UPDATE"""
)
LOCK_LATEST_SENDING_ATTEMPT = text(
    """SELECT attempt_no, outcome
    FROM delivery_attempts
    WHERE org_id=:org AND delivery_id=:delivery_id AND outcome='SENDING'
    ORDER BY attempt_no DESC
    LIMIT 1
    FOR UPDATE"""
)
SELECT_ORIGIN_REQUEST_ID = text(
    """SELECT request_id FROM report_audit_logs
    WHERE org_id=:org AND report_id=:report_id AND action IN ('QUEUE', 'RETRY')
    ORDER BY version DESC
    LIMIT 1"""
)
UPDATE_ATTEMPT = text(
    """UPDATE delivery_attempts
    SET ended_at=:ended_at, outcome=:outcome, error_code=:error_code, provider_ref=:provider_ref
    WHERE org_id=:org AND delivery_id=:delivery_id AND attempt_no=:attempt_no"""
)
UPDATE_DELIVERY_ACCEPTED = text(
    """UPDATE deliveries
    SET state='ACCEPTED', lease_until=NULL, accepted_at=:accepted_at,
        provider_ref=:provider_ref, error_code=NULL
    WHERE org_id=:org AND id=:delivery_id"""
)
UPDATE_DELIVERY_NON_ACCEPTED = text(
    """UPDATE deliveries
    SET state=:state, lease_until=NULL, error_code=:error_code
    WHERE org_id=:org AND id=:delivery_id"""
)
UPDATE_REPORT_SENT = text(
    """UPDATE reports
    SET status='SENT', sent_at=:sent_at, version=:new_version, updated_at=:updated_at
    WHERE org_id=:org AND id=:report_id AND version=:version"""
)
UPDATE_REPORT_VERSION = text(
    """UPDATE reports
    SET version=:new_version, updated_at=:updated_at
    WHERE org_id=:org AND id=:report_id AND version=:version"""
)
SELECT_EXPIRED_CANDIDATES = text(
    """SELECT org_id, id, report_id
    FROM deliveries
    WHERE state='SENDING' AND lease_until IS NOT NULL AND lease_until <= :now
    ORDER BY lease_until ASC, id ASC"""
)


@dataclass(frozen=True)
class Attempt:
    """선점된 발송 시도."""

    org_id: str
    delivery_id: UUID
    report_id: UUID
    attempt_no: int
    started_at: datetime
    lease_until: datetime
    approval_hash: str


@dataclass(frozen=True)
class Outcome:
    """전송 처리 결과."""

    delivery_id: UUID
    attempt_no: int
    state: DeliveryState
    applied: bool
    provider_ref: str | None = None
    error_code: str | None = None


def validate_recipient_channel(*, user_id: str | None, channel: str) -> bool:
    """개인 수신처는 EMAIL만 허용하고 개인 Slack은 차단한다."""
    if channel == "EMAIL":
        return True
    if channel == "SLACK":
        return user_id is None
    return False


def claim(now: datetime | None = None) -> Attempt | None:
    """SKIP LOCKED로 대기 발송 1건을 선점하고 60초 임대와 시도를 커밋한다."""
    at = now or clock.now()
    lease_until = at + timedelta(seconds=LEASE_SECONDS)
    with transaction() as tx:
        row = tx.execute(CLAIM_DELIVERY, {"lease_until": lease_until}).first()
        if row is None:
            return None
        org_id: str = row.org_id
        delivery_id: UUID = row.id
        report_id: UUID = row.report_id
        approval_hash: str = row.approval_hash
        attempt_no = int(
            tx.scalar(NEXT_ATTEMPT_NO, {"org": org_id, "delivery_id": delivery_id}) or 1
        )
        tx.execute(
            INSERT_ATTEMPT,
            {
                "org": org_id,
                "delivery_id": delivery_id,
                "attempt_no": attempt_no,
                "started_at": at,
            },
        )
    return Attempt(
        org_id=org_id,
        delivery_id=delivery_id,
        report_id=report_id,
        attempt_no=attempt_no,
        started_at=at,
        lease_until=lease_until,
        approval_hash=approval_hash,
    )


def _prepare_dispatch(
    attempt: Attempt, at: datetime
) -> tuple[Literal["SEND", "BLOCK", "SKIP"], str | None, DeliveryPayload | None]:
    """전송 직전 승인 지문·수신처 동의·채널을 DB 읽기 연결에서 재확인한다."""
    with read() as db:
        delivery = (
            db.execute(
                READ_DELIVERY,
                {"org": attempt.org_id, "delivery_id": attempt.delivery_id},
            )
            .mappings()
            .one_or_none()
        )
        if (
            delivery is None
            or delivery["state"] != "SENDING"
            or delivery["lease_until"] is None
            or delivery["lease_until"] != attempt.lease_until
            or at >= delivery["lease_until"]
        ):
            return ("SKIP", None, None)

        att_outcome = db.scalar(
            READ_ATTEMPT,
            {
                "org": attempt.org_id,
                "delivery_id": attempt.delivery_id,
                "attempt_no": attempt.attempt_no,
            },
        )
        if att_outcome != "SENDING":
            return ("SKIP", None, None)

        org_active = db.scalar(READ_ORG_ACTIVE, {"org": attempt.org_id})
        if not org_active:
            return ("BLOCK", "ORG_INACTIVE", None)

        report = (
            db.execute(
                READ_REPORT,
                {"org": attempt.org_id, "report_id": attempt.report_id},
            )
            .mappings()
            .one_or_none()
        )
        if report is None or report["status"] != "APPROVED":
            return ("BLOCK", "INVALID_STATE", None)

        rec = (
            db.execute(
                READ_RECIPIENT,
                {"org": attempt.org_id, "recipient_id": report["recipient_id"]},
            )
            .mappings()
            .one_or_none()
        )
        if rec is None:
            return ("BLOCK", "RECIPIENT_UNAVAILABLE", None)
        if int(rec["version"]) != int(report["recipient_version"]):
            return ("BLOCK", "RECIPIENT_CHANGED", None)
        if not (
            rec["active"]
            and rec["consent_at"] is not None
            and rec["revoked_at"] is None
        ):
            return ("BLOCK", "RECIPIENT_UNAVAILABLE", None)
        if not validate_recipient_channel(
            user_id=rec["user_id"], channel=str(rec["channel"])
        ):
            return ("BLOCK", "RECIPIENT_UNAVAILABLE", None)

        facts = db.scalar(
            READ_FACTS,
            {"org": attempt.org_id, "gen_id": report["generation_id"]},
        )
        if not isinstance(facts, dict):
            return ("BLOCK", "APPROVAL_MISMATCH", None)
        snapshot = {
            "body": report["body"],
            "facts": facts,
            "channel": rec["channel"],
            "recipientId": str(report["recipient_id"]),
            "recipientVersion": int(report["recipient_version"]),
            "rendererVersion": facts.get("rendererVersion"),
        }
        try:
            expected = approval_digest(snapshot)
        except ValueError:
            return ("BLOCK", "APPROVAL_MISMATCH", None)

        rep_hash = report["approval_hash"]
        del_hash = delivery["approval_hash"]
        if (
            not isinstance(rep_hash, str)
            or not isinstance(del_hash, str)
            or not hmac.compare_digest(expected, rep_hash)
            or not hmac.compare_digest(expected, del_hash)
        ):
            return ("BLOCK", "APPROVAL_MISMATCH", None)

        try:
            message = render_message(facts, str(report["body"]))
        except ValueError:
            # 승인한 내용을 그대로 만들 수 없으면 본문만이라도 보내지 않는다.
            return ("BLOCK", "APPROVAL_MISMATCH", None)

        payload = DeliveryPayload(
            delivery_id=attempt.delivery_id,
            channel=str(rec["channel"]),
            target_ref=str(rec["secret_ref"]),
            body=message,
            approval_hash=expected,
        )
        return ("SEND", None, payload)


_SAFE_CODE = re.compile(r"[A-Z][A-Z0-9_]{1,63}")


def _safe_code(code: object, fallback: str) -> str:
    """어댑터가 준 오류 코드를 정규화 코드 형식으로만 받는다.

    제공자 원문 오류(수신 주소·응답 문구 포함 가능)는 저장·로그·감사·응답으로
    내보내지 않는다(PROJECT §4-5, 코드 규칙 §2-6). 형식이 아니면 fallback으로 바꾼다.
    """
    if isinstance(code, str) and _SAFE_CODE.fullmatch(code):
        return code
    return fallback


def _invoke_adapter(
    payload: DeliveryPayload,
    adapters: Mapping[str, DeliveryAdapter],
) -> tuple[DeliveryState, str | None, str | None]:
    """DB 잠금 밖에서 채널 어댑터를 호출한다. 원문·비밀은 로그에 남기지 않는다."""
    adapter = adapters.get(payload.channel)
    if adapter is None:
        return ("FAILED", None, "ADAPTER_NOT_CONFIGURED")
    try:
        result = adapter.send(payload)
    except DeliveryRejectedError as exc:
        code = _safe_code(exc.error_code, "PROVIDER_REJECTED")
        log.info("delivery rejected delivery_id=%s code=%s", payload.delivery_id, code)
        return ("FAILED", None, code)
    except (TimeoutError, OSError):
        log.warning(
            "delivery uncertain delivery_id=%s code=PROVIDER_TIMEOUT",
            payload.delivery_id,
        )
        return ("UNKNOWN", None, "PROVIDER_TIMEOUT")
    except Exception:  # noqa: BLE001 - 예기치 않은 외부 오류는 불명(UNKNOWN)으로 격리
        log.warning(
            "delivery uncertain delivery_id=%s code=DELIVERY_UNCERTAIN",
            payload.delivery_id,
        )
        return ("UNKNOWN", None, "DELIVERY_UNCERTAIN")

    if result.status == "ACCEPTED":
        ref = (
            result.provider_ref.strip() if isinstance(result.provider_ref, str) else ""
        )
        if not ref:
            return ("UNKNOWN", None, "MISSING_PROVIDER_REF")
        return ("ACCEPTED", ref, None)
    if result.status == "FAILED":
        return ("FAILED", None, _safe_code(result.error_code, "PROVIDER_REJECTED"))
    return ("UNKNOWN", None, _safe_code(result.error_code, "DELIVERY_UNCERTAIN"))


def _origin_request_id(
    tx: Connection, org_id: str, report_id: UUID, fallback: UUID
) -> UUID:
    found = tx.scalar(SELECT_ORIGIN_REQUEST_ID, {"org": org_id, "report_id": report_id})
    return found if isinstance(found, UUID) else fallback


def _apply_final_state(
    tx: Connection,
    *,
    org_id: str,
    delivery_id: UUID,
    report: Mapping,
    attempt_no: int,
    state: DeliveryState,
    provider_ref: str | None,
    error_code: str | None,
    at: datetime,
) -> None:
    """잠금된 report·delivery·attempt에 최종 상태를 반영하고 감사를 기록한다."""
    tx.execute(
        UPDATE_ATTEMPT,
        {
            "org": org_id,
            "delivery_id": delivery_id,
            "attempt_no": attempt_no,
            "ended_at": at,
            "outcome": state,
            "error_code": None if state == "ACCEPTED" else error_code,
            "provider_ref": provider_ref if state == "ACCEPTED" else None,
        },
    )
    if state == "ACCEPTED":
        tx.execute(
            UPDATE_DELIVERY_ACCEPTED,
            {
                "org": org_id,
                "delivery_id": delivery_id,
                "accepted_at": at,
                "provider_ref": provider_ref,
            },
        )
    else:
        tx.execute(
            UPDATE_DELIVERY_NON_ACCEPTED,
            {
                "org": org_id,
                "delivery_id": delivery_id,
                "state": state,
                "error_code": error_code,
            },
        )

    cur_version = int(report["version"])
    new_version = cur_version + 1
    if state == "ACCEPTED":
        updated = tx.execute(
            UPDATE_REPORT_SENT,
            {
                "org": org_id,
                "report_id": report["id"],
                "sent_at": at,
                "new_version": new_version,
                "updated_at": at,
                "version": cur_version,
            },
        )
        after_status = "SENT"
    else:
        updated = tx.execute(
            UPDATE_REPORT_VERSION,
            {
                "org": org_id,
                "report_id": report["id"],
                "new_version": new_version,
                "updated_at": at,
                "version": cur_version,
            },
        )
        after_status = str(report["status"])
    if updated.rowcount != 1:
        raise RuntimeError("report version conflict")

    body_hash = hashlib.sha256(str(report["body"]).encode("utf-8")).hexdigest()
    origin_req_id = _origin_request_id(tx, org_id, report["id"], delivery_id)
    append_audit(
        tx,
        {
            "orgId": org_id,
            "reportId": report["id"],
            "version": new_version,
            "actorId": None,
            "action": state,
            "beforeStatus": str(report["status"]),
            "afterStatus": after_status,
            "reason": None if state == "ACCEPTED" else error_code,
            "recordedAt": at,
            "requestId": origin_req_id,
            "bodyHash": body_hash,
        },
    )


def _record_outcome(
    attempt: Attempt,
    state: DeliveryState,
    provider_ref: str | None,
    error_code: str | None,
    at: datetime,
) -> Outcome:
    """보고서 → 발송 → 시도 순으로 재잠금 후 현재 시도에만 결과를 반영한다."""
    with transaction() as tx:
        report = (
            tx.execute(
                LOCK_REPORT,
                {"org": attempt.org_id, "report_id": attempt.report_id},
            )
            .mappings()
            .one_or_none()
        )
        delivery = (
            tx.execute(
                LOCK_DELIVERY,
                {"org": attempt.org_id, "delivery_id": attempt.delivery_id},
            )
            .mappings()
            .one_or_none()
        )
        att_row = (
            tx.execute(
                LOCK_ATTEMPT,
                {
                    "org": attempt.org_id,
                    "delivery_id": attempt.delivery_id,
                    "attempt_no": attempt.attempt_no,
                },
            )
            .mappings()
            .one_or_none()
        )
        if (
            report is None
            or delivery is None
            or att_row is None
            or delivery["state"] != "SENDING"
            or att_row["outcome"] != "SENDING"
            or delivery["lease_until"] is None
            or delivery["lease_until"] != attempt.lease_until
            or at >= delivery["lease_until"]
            or (state == "ACCEPTED" and report["status"] != "APPROVED")
        ):
            return Outcome(
                delivery_id=attempt.delivery_id,
                attempt_no=attempt.attempt_no,
                state=state,
                applied=False,
                provider_ref=provider_ref,
                error_code=error_code,
            )

        _apply_final_state(
            tx,
            org_id=attempt.org_id,
            delivery_id=attempt.delivery_id,
            report=report,
            attempt_no=attempt.attempt_no,
            state=state,
            provider_ref=provider_ref,
            error_code=error_code,
            at=at,
        )
    return Outcome(
        delivery_id=attempt.delivery_id,
        attempt_no=attempt.attempt_no,
        state=state,
        applied=True,
        provider_ref=provider_ref,
        error_code=error_code,
    )


def dispatch(
    attempt: Attempt,
    *,
    adapters: Mapping[str, DeliveryAdapter] | None = None,
    now: datetime | None = None,
) -> Outcome:
    """선점된 시도를 재검증·외부 전송·결과 반영한다."""
    check_at = now or clock.now()
    decision, block_code, payload = _prepare_dispatch(attempt, check_at)
    if decision == "SEND":
        # 앞의 읽기 연결을 놓은 뒤 최신 자료에서 대상을 다시 본다.
        block_code = stopped(attempt.org_id, attempt.report_id)
        decision = "BLOCK" if block_code else "SEND"
    if decision == "SKIP":
        return Outcome(
            delivery_id=attempt.delivery_id,
            attempt_no=attempt.attempt_no,
            state="UNKNOWN",
            applied=False,
        )
    if decision == "BLOCK":
        log.info(
            "delivery blocked delivery_id=%s code=%s",
            attempt.delivery_id,
            block_code,
        )
        finish_at = now or clock.now()
        return _record_outcome(
            attempt,
            "FAILED",
            None,
            block_code or "INVALID_STATE",
            finish_at,
        )
    if payload is None:
        return Outcome(
            delivery_id=attempt.delivery_id,
            attempt_no=attempt.attempt_no,
            state="UNKNOWN",
            applied=False,
        )
    state, provider_ref, error_code = _invoke_adapter(
        payload, adapters if adapters is not None else default_adapters()
    )
    finish_at = now or clock.now()
    return _record_outcome(attempt, state, provider_ref, error_code, finish_at)


def expire_leases(now: datetime | None = None) -> int:
    """임대가 만료된 SENDING 건을 UNKNOWN으로 복구한다(자동 재전송 금지)."""
    at = now or clock.now()
    with read() as db:
        candidates = db.execute(SELECT_EXPIRED_CANDIDATES, {"now": at}).all()

    expired = 0
    for row in candidates:
        org_id: str = row.org_id
        delivery_id: UUID = row.id
        report_id: UUID = row.report_id
        with transaction() as tx:
            report = (
                tx.execute(LOCK_REPORT, {"org": org_id, "report_id": report_id})
                .mappings()
                .one_or_none()
            )
            delivery = (
                tx.execute(LOCK_DELIVERY, {"org": org_id, "delivery_id": delivery_id})
                .mappings()
                .one_or_none()
            )
            att = (
                tx.execute(
                    LOCK_LATEST_SENDING_ATTEMPT,
                    {"org": org_id, "delivery_id": delivery_id},
                )
                .mappings()
                .one_or_none()
            )
            if (
                report is None
                or delivery is None
                or att is None
                or delivery["state"] != "SENDING"
                or delivery["lease_until"] is None
                or at < delivery["lease_until"]
            ):
                continue
            _apply_final_state(
                tx,
                org_id=org_id,
                delivery_id=delivery_id,
                report=report,
                attempt_no=int(att["attempt_no"]),
                state="UNKNOWN",
                provider_ref=None,
                error_code="LEASE_EXPIRED",
                at=at,
            )
            expired += 1
    return expired


def run_once(
    now: datetime | None = None,
    *,
    adapters: Mapping[str, DeliveryAdapter] | None = None,
) -> Outcome | None:
    """대기 중인 발송 1건을 선점·전송한다."""
    attempt = claim(now)
    if attempt is None:
        return None
    return dispatch(attempt, adapters=adapters, now=now)


def run_pending(
    now: datetime | None = None,
    *,
    adapters: Mapping[str, DeliveryAdapter] | None = None,
) -> int:
    """만료된 임대를 복구한 뒤 대기 발송을 모두 처리하고 처리 건수를 반환한다."""
    expire_leases(now)
    done = 0
    while run_once(now, adapters=adapters) is not None:
        done += 1
    return done
