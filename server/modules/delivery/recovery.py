"""C2.1 확정 실패 재시도(retry)와 불명 결과 대사(reconcile)."""

from datetime import datetime
import hashlib
import hmac
from typing import Literal
from uuid import UUID

from app import clock
from app.db import transaction
from app.errors import DomainError
from core import append_audit
from core.ports import Scope, lock_report
from sqlalchemy import Connection, text

from .queue import _verify_approval
from .recipients import resolve_in_tx

MAX_ATTEMPTS = 3

SELECT_DELIVERY_REPORT = text(
    "SELECT report_id FROM deliveries WHERE org_id=:org AND id=:id"
)
LOCK_DELIVERY = text(
    """SELECT id, report_id, state, approval_hash
    FROM deliveries WHERE org_id=:org AND id=:id FOR UPDATE"""
)
SELECT_ATTEMPT_STATS = text(
    """SELECT COUNT(*) AS cnt, COALESCE(MAX(attempt_no), 0) AS max_no
    FROM delivery_attempts WHERE org_id=:org AND delivery_id=:id"""
)
REQUEUE_DELIVERY = text(
    """UPDATE deliveries
    SET state='QUEUED', lease_until=NULL, error_code=NULL
    WHERE org_id=:org AND id=:id AND state='FAILED'"""
)
RECONCILE_ACCEPTED_DELIVERY = text(
    """UPDATE deliveries
    SET state='ACCEPTED', lease_until=NULL, accepted_at=:now,
        provider_ref=:evidence_ref, error_code=NULL
    WHERE org_id=:org AND id=:id AND state='UNKNOWN'"""
)
RECONCILE_FAILED_DELIVERY = text(
    """UPDATE deliveries
    SET state='FAILED', lease_until=NULL, error_code='RECONCILED_FAILED'
    WHERE org_id=:org AND id=:id AND state='UNKNOWN'"""
)
BUMP_REPORT_APPROVED = text(
    """UPDATE reports SET version=:new_version, updated_at=:now
    WHERE org_id=:org AND id=:report_id AND version=:version"""
)
BUMP_REPORT_SENT = text(
    """UPDATE reports
    SET status='SENT', sent_at=:now, version=:new_version, updated_at=:now
    WHERE org_id=:org AND id=:report_id AND version=:version"""
)


def _normalize_evidence(evidence_ref: str) -> str:
    if not isinstance(evidence_ref, str):
        raise DomainError(422, "INVALID_INPUT", field="evidenceRef")
    normalized = evidence_ref.strip()
    if not normalized or len(normalized) > 128:
        raise DomainError(422, "INVALID_INPUT", field="evidenceRef")
    return normalized


def _lock_report_and_delivery(
    tx: Connection, scope: Scope, delivery_id: UUID, version: int
):
    """PROJECT.md §4-2 잠금 순서(report -> delivery)를 지켜 두 행을 잠근다."""
    report_id = tx.scalar(
        SELECT_DELIVERY_REPORT, {"org": scope.orgId, "id": delivery_id}
    )
    if report_id is None:
        raise DomainError(404, "NOT_FOUND")
    report = lock_report(tx, scope, report_id, version)
    delivery = (
        tx.execute(LOCK_DELIVERY, {"org": scope.orgId, "id": delivery_id})
        .mappings()
        .one_or_none()
    )
    if delivery is None or delivery["report_id"] != report["id"]:
        raise DomainError(404, "NOT_FOUND")
    return report, delivery


def retry_in_tx(
    tx: Connection,
    scope: Scope,
    delivery_id: UUID,
    version: int,
    now: datetime,
) -> dict:
    """확정 실패(FAILED) 발송을 동일 delivery 행으로 재등록한다(최대 3회 시도)."""
    if scope.actor.role != "APPROVER":
        raise DomainError(403, "FORBIDDEN")

    report, delivery = _lock_report_and_delivery(tx, scope, delivery_id, version)
    if report["status"] != "APPROVED" or delivery["state"] != "FAILED":
        raise DomainError(400, "INVALID_STATE")

    stats = (
        tx.execute(SELECT_ATTEMPT_STATS, {"org": scope.orgId, "id": delivery_id})
        .mappings()
        .one()
    )
    if int(stats["cnt"]) >= MAX_ATTEMPTS or int(stats["max_no"]) >= MAX_ATTEMPTS:
        raise DomainError(400, "RETRY_EXHAUSTED")

    recipient = resolve_in_tx(
        tx,
        scope,
        report["recipient_id"],
        int(report["recipient_version"]),
    )
    if recipient["userId"] is not None and recipient["channel"] != "EMAIL":
        raise DomainError(400, "RECIPIENT_UNAVAILABLE")
    expected_hash = _verify_approval(tx, scope, report, recipient["channel"])
    delivery_hash = delivery["approval_hash"]
    if not isinstance(delivery_hash, str) or not hmac.compare_digest(
        expected_hash, delivery_hash
    ):
        raise DomainError(400, "INVALID_STATE")

    requeued = tx.execute(REQUEUE_DELIVERY, {"org": scope.orgId, "id": delivery_id})
    if requeued.rowcount != 1:
        raise DomainError(400, "INVALID_STATE")

    new_version = version + 1
    updated = tx.execute(
        BUMP_REPORT_APPROVED,
        {
            "org": scope.orgId,
            "report_id": report["id"],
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
            "reportId": report["id"],
            "version": new_version,
            "actorId": scope.actor.id,
            "action": "RETRY",
            "beforeStatus": "APPROVED",
            "afterStatus": "APPROVED",
            "reason": None,
            "recordedAt": now,
            "requestId": scope.requestId,
            "bodyHash": body_hash,
        },
    )
    return {
        "reportId": str(report["id"]),
        "version": new_version,
        "status": "APPROVED",
        "deliveryId": str(delivery_id),
    }


def retry(scope: Scope, delivery_id: UUID, version: int) -> dict:
    """확정 실패 재시도 도메인 진입점."""
    with transaction() as tx:
        return retry_in_tx(tx, scope, delivery_id, version, clock.now())


def reconcile_in_tx(
    tx: Connection,
    scope: Scope,
    delivery_id: UUID,
    version: int,
    outcome: Literal["ACCEPTED", "FAILED"],
    evidence_ref: str,
    now: datetime,
) -> dict:
    """불명(UNKNOWN) 발송에 제공자 증빙을 대사해 ACCEPTED/FAILED를 반영한다.

    기존 UNKNOWN 시도는 변경·삭제하지 않고 보존한다.
    """
    if scope.actor.role != "ADMIN":
        raise DomainError(403, "FORBIDDEN")
    if outcome not in ("ACCEPTED", "FAILED"):
        raise DomainError(422, "INVALID_INPUT", field="outcome")
    normalized_ref = _normalize_evidence(evidence_ref)

    report, delivery = _lock_report_and_delivery(tx, scope, delivery_id, version)
    if report["status"] != "APPROVED" or delivery["state"] != "UNKNOWN":
        raise DomainError(400, "INVALID_STATE")

    new_version = version + 1
    if outcome == "ACCEPTED":
        dlv_updated = tx.execute(
            RECONCILE_ACCEPTED_DELIVERY,
            {
                "org": scope.orgId,
                "id": delivery_id,
                "now": now,
                "evidence_ref": normalized_ref,
            },
        )
        if dlv_updated.rowcount != 1:
            raise DomainError(400, "INVALID_STATE")
        rep_updated = tx.execute(
            BUMP_REPORT_SENT,
            {
                "org": scope.orgId,
                "report_id": report["id"],
                "version": version,
                "new_version": new_version,
                "now": now,
            },
        )
        after_status = "SENT"
    else:
        dlv_updated = tx.execute(
            RECONCILE_FAILED_DELIVERY,
            {"org": scope.orgId, "id": delivery_id},
        )
        if dlv_updated.rowcount != 1:
            raise DomainError(400, "INVALID_STATE")
        rep_updated = tx.execute(
            BUMP_REPORT_APPROVED,
            {
                "org": scope.orgId,
                "report_id": report["id"],
                "version": version,
                "new_version": new_version,
                "now": now,
            },
        )
        after_status = "APPROVED"

    if rep_updated.rowcount != 1:
        raise DomainError(409, "VERSION_CONFLICT")

    body_hash = hashlib.sha256(str(report["body"]).encode("utf-8")).hexdigest()
    append_audit(
        tx,
        {
            "orgId": scope.orgId,
            "reportId": report["id"],
            "version": new_version,
            "actorId": scope.actor.id,
            "action": "RECONCILE",
            "beforeStatus": "APPROVED",
            "afterStatus": after_status,
            "reason": normalized_ref,
            "recordedAt": now,
            "requestId": scope.requestId,
            "bodyHash": body_hash,
        },
    )
    return {
        "reportId": str(report["id"]),
        "version": new_version,
        "status": after_status,
    }


def reconcile(
    scope: Scope,
    delivery_id: UUID,
    version: int,
    outcome: Literal["ACCEPTED", "FAILED"],
    evidence_ref: str,
) -> dict:
    """불명 결과 대사 도메인 진입점."""
    with transaction() as tx:
        return reconcile_in_tx(
            tx, scope, delivery_id, version, outcome, evidence_ref, clock.now()
        )
