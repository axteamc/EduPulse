"""격리 합성 시험 전용. 기본 워커에 등록하지 않는다."""

import os
import re
from dataclasses import dataclass, field
from uuid import UUID
from email.message import EmailMessage
from email.policy import SMTP
from typing import Protocol
from sqlalchemy import text
from app.db import read
from . import worker
from .adapters import AdapterResult, DeliveryAdapter, DeliveryPayload


@dataclass(frozen=True)
class Route:
    org: str
    user: str | None
    recipient: UUID
    version: int
    ref: str = field(repr=False)
    address: str = field(repr=False)


def open_trial(book: tuple[Route, ...], org: str, user: str | None) -> Route | None:
    """기관 요약(None)과 본인 이메일을 구별한다. 미등록이면 운영자 등록이 필요하다."""
    if os.environ.get("D0_MODE") != "local":
        raise ValueError("local only")
    targets = {(r.org, r.user): r for r in book}
    if any(
        len(set(column)) != len(book)
        for column in (
            targets,
            [r.recipient for r in book],
            [r.ref for r in book],
            [r.address for r in book],
        )
    ):
        raise ValueError("ambiguous route")
    for r in book:
        if (
            not r.org
            or r.user == ""
            or r.version < 1
            or not re.fullmatch(r"local/[a-z0-9-]+", r.ref)
            or not re.fullmatch(r"[a-z0-9-]{1,64}@example\.invalid", r.address)
        ):
            raise ValueError("invalid trial route")
    return targets.get((org, user))


@dataclass(frozen=True)
class Approval:
    route: Route
    report: UUID
    digest: str = field(repr=False)
    message: str = field(repr=False)


class LocalMailbox(Protocol):
    def resolve(self, ref: str) -> str | None: ...

    def submit(
        self, key: UUID, envelope: tuple[str, ...], wire: bytes
    ) -> tuple[str, str | None]: ...


@dataclass(frozen=True)
class TrialEmail:
    approved: Approval
    delivery: UUID
    mailbox: LocalMailbox

    def matches(self, attempt: worker.Attempt) -> bool:
        a = self.approved
        r = a.route
        if (
            attempt.org_id,
            attempt.report_id,
            attempt.delivery_id,
            attempt.approval_hash,
        ) != (r.org, a.report, self.delivery, a.digest):
            return False
        if r.user is not None or open_trial((r,), r.org, None) != r:
            return False
        with read() as db:
            row = db.execute(
                text("""
                SELECT c.id,c.version,c.secret_ref,c.user_id,c.channel
                FROM deliveries d JOIN reports p ON (p.org_id,p.id)=(d.org_id,d.report_id)
                JOIN recipients c ON (c.org_id,c.id)=(p.org_id,p.recipient_id)
                WHERE d.org_id=:org AND d.id=:delivery AND p.id=:report
            """),
                dict(org=r.org, delivery=self.delivery, report=a.report),
            ).first()
        return row is not None and tuple(row) == (
            r.recipient,
            r.version,
            r.ref,
            None,
            "EMAIL",
        )

    def dispatch(self, attempt: worker.Attempt) -> worker.Outcome:
        adapters: dict[str, DeliveryAdapter] = {}
        if self.matches(attempt):
            route = self.approved.route
            try:
                address = self.mailbox.resolve(route.ref)
            except OSError:
                address = None
            # 주소 해석을 마친 뒤 워커가 임대·시도·동의·지문을 최종 검사한다.
            # 공통 EMAIL 검사는 개인용도 허용하므로 기관용 연결을 다시 확인한다.
            if address == route.address and self.matches(attempt):
                adapters["EMAIL"] = _ResolvedEmail(
                    self.approved, self.delivery, self.mailbox
                )
        return worker.dispatch(attempt, adapters=adapters)


@dataclass(frozen=True)
class _ResolvedEmail:
    approved: Approval
    delivery: UUID
    mailbox: LocalMailbox

    def send(self, payload: DeliveryPayload) -> AdapterResult:
        a = self.approved
        r = a.route
        if (
            os.environ.get("D0_MODE") != "local"
            or r.user is not None
            or open_trial((r,), r.org, None) != r
            or payload
            != DeliveryPayload(self.delivery, "EMAIL", r.ref, a.message, a.digest)
        ):
            return AdapterResult("FAILED", error_code="TRIAL_MISMATCH")
        msg = EmailMessage(policy=SMTP)
        msg["To"] = r.address
        msg["From"] = "trial@example.invalid"
        msg["Message-ID"] = f"<{self.delivery}@example.invalid>"
        msg.set_content(a.message, charset="utf-8", cte="base64")
        status, ref = self.mailbox.submit(self.delivery, (r.address,), msg.as_bytes())
        if status == "REJECTED" and ref is None:
            return AdapterResult("FAILED", error_code="PROVIDER_REJECTED")
        if status == "ACCEPTED" and ref and re.fullmatch(r"receipt-[0-9a-f]{32}", ref):
            return AdapterResult("ACCEPTED", ref)
        return AdapterResult("UNKNOWN", error_code="DELIVERY_UNCERTAIN")
