"""C1.1 발송 접수(queue)와 발송 결과 조회."""

from datetime import datetime
import hashlib
import hmac
from uuid import UUID, uuid4

from app import clock
from app.db import transaction
from app.errors import DomainError
from core import append_audit
from core.ports import Scope, approval_digest, lock_report
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from .adapters import PRACTICE_PREFIX, practicing
from .recipients import resolve_in_tx

SELECT_FACTS = text("SELECT facts FROM generations WHERE org_id=:org AND id=:gen_id")
SELECT_EXISTING = text(
    "SELECT 1 FROM deliveries WHERE org_id=:org AND report_id=:report_id"
)
INSERT_DELIVERY = text(
    """INSERT INTO deliveries
    (org_id, id, report_id, requested_by, approval_hash, state, created_at)
    VALUES (:org, :id, :report_id, :requested_by, :approval_hash, 'QUEUED', :now)"""
)
BUMP_REPORT = text(
    """UPDATE reports SET version=:new_version, updated_at=:now
    WHERE org_id=:org AND id=:report_id AND version=:version"""
)
SELECT_DELIVERY = text(
    """SELECT id, report_id, state, created_at, accepted_at, provider_ref, error_code
    FROM deliveries WHERE org_id=:org AND id=:id"""
)
SELECT_ATTEMPTS = text(
    """SELECT attempt_no, started_at, ended_at, outcome, error_code
    FROM delivery_attempts WHERE org_id=:org AND delivery_id=:id
    ORDER BY attempt_no ASC"""
)


def _verify_approval(tx: Connection, scope: Scope, report, channel: str) -> str:
    facts = tx.scalar(
        SELECT_FACTS, {"org": scope.orgId, "gen_id": report["generation_id"]}
    )
    if not isinstance(facts, dict):
        raise DomainError(400, "INVALID_STATE")
    snapshot = {
        "body": report["body"],
        "facts": facts,
        "channel": channel,
        "recipientId": str(report["recipient_id"]),
        "recipientVersion": int(report["recipient_version"]),
        "rendererVersion": facts.get("rendererVersion"),
    }
    try:
        expected = approval_digest(snapshot)
    except ValueError:
        raise DomainError(400, "INVALID_STATE") from None
    stored = report["approval_hash"]
    if not isinstance(stored, str) or not hmac.compare_digest(expected, stored):
        raise DomainError(400, "INVALID_STATE")
    return stored


def queue_in_tx(
    tx: Connection,
    scope: Scope,
    report_id: UUID,
    version: int,
    now: datetime,
) -> dict:
    """호출자의 트랜잭션 안에서 잠금·검증·QUEUED 저장·버전 증가·감사를 함께 수행한다."""
    report = lock_report(tx, scope, report_id, version)
    if report["status"] != "APPROVED":
        raise DomainError(400, "INVALID_STATE")

    recipient = resolve_in_tx(
        tx,
        scope,
        report["recipient_id"],
        int(report["recipient_version"]),
    )
    if recipient["userId"] is not None and recipient["channel"] != "EMAIL":
        raise DomainError(400, "RECIPIENT_UNAVAILABLE")

    approval_hash = _verify_approval(tx, scope, report, recipient["channel"])

    if (
        tx.scalar(SELECT_EXISTING, {"org": scope.orgId, "report_id": report_id})
        is not None
    ):
        raise DomainError(409, "DELIVERY_EXISTS")

    delivery_id = uuid4()
    try:
        with tx.begin_nested():
            tx.execute(
                INSERT_DELIVERY,
                {
                    "org": scope.orgId,
                    "id": delivery_id,
                    "report_id": report_id,
                    "requested_by": scope.actor.id,
                    "approval_hash": approval_hash,
                    "now": now,
                },
            )
    except IntegrityError as exc:
        diag = getattr(exc.orig, "diag", None)
        if getattr(diag, "constraint_name", None) == "deliveries_org_id_report_id_key":
            raise DomainError(409, "DELIVERY_EXISTS") from None
        raise

    new_version = version + 1
    updated = tx.execute(
        BUMP_REPORT,
        {
            "org": scope.orgId,
            "report_id": report_id,
            "version": version,
            "new_version": new_version,
            "now": now,
        },
    )
    if updated.rowcount != 1:
        raise DomainError(409, "VERSION_CONFLICT")

    body_hash = hashlib.sha256(str(report["body"]).encode("utf-8")).hexdigest()
    append_audit(
        tx,
        {
            "orgId": scope.orgId,
            "reportId": report_id,
            "version": new_version,
            "actorId": scope.actor.id,
            "action": "QUEUE",
            "beforeStatus": "APPROVED",
            "afterStatus": "APPROVED",
            "reason": None,
            "recordedAt": now,
            "requestId": scope.requestId,
            "bodyHash": body_hash,
        },
    )
    return {
        "reportId": str(report_id),
        "version": new_version,
        "status": "APPROVED",
        "deliveryId": str(delivery_id),
    }


def queue(scope: Scope, report_id: UUID, version: int) -> dict:
    """발송 접수 도메인 진입점."""
    with transaction() as tx:
        return queue_in_tx(tx, scope, report_id, version, clock.now())


def get_delivery(db: Connection, scope: Scope, delivery_id: UUID) -> dict:
    """발송 상태와 시도 이력을 조회한다."""
    row = db.execute(SELECT_DELIVERY, {"org": scope.orgId, "id": delivery_id}).first()
    if row is None:
        raise DomainError(404, "NOT_FOUND")
    attempts = db.execute(
        SELECT_ATTEMPTS, {"org": scope.orgId, "id": delivery_id}
    ).all()
    # 접수한 뒤에는 서버 설정이 바뀌어도 그때 연습이었는지를 말한다.
    accepted = row.state == "ACCEPTED"
    practice = (
        str(row.provider_ref).startswith(PRACTICE_PREFIX) if accepted else practicing()
    )
    return {
        "id": str(row.id),
        "reportId": str(row.report_id),
        "state": row.state,
        "createdAt": clock.iso(row.created_at),
        "acceptedAt": clock.iso(row.accepted_at),
        "providerRef": row.provider_ref,
        "errorCode": row.error_code,
        "attempts": [
            {
                "attemptNo": int(a.attempt_no),
                "startedAt": clock.iso(a.started_at),
                "endedAt": clock.iso(a.ended_at),
                "outcome": a.outcome,
                "errorCode": a.error_code,
            }
            for a in attempts
        ],
        "practice": practice,
    }
