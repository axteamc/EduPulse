"""C1.1·C2.1 HTTP: 주소록(recipients), 발송(send·delivery), 재시도(retry), 대사(reconcile)."""

from typing import Annotated, Literal
from uuid import UUID

from app import clock
from app.db import read, transaction
from app.deps import (
    CourseId,
    Limit,
    delivery_scope,
    org_scope,
    reach_of,
    require_course,
)
from core import execute_once
from core.ports import Scope, Window
from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, field_validator

from .adapters import PRACTICE_PREFIX
from .queue import get_delivery, queue_in_tx
from .recipients import list_recipients
from .recovery import reconcile_in_tx, retry_in_tx
from .support import Kind, listed

routes = APIRouter(prefix="/api/v1/orgs/{orgId}")
ReadAccess = Annotated[Scope, Depends(org_scope("REQUESTER", "APPROVER", "ADMIN"))]
OneAccess = Annotated[Scope, Depends(delivery_scope("REQUESTER", "APPROVER", "ADMIN"))]
SupportAccess = Annotated[Scope, Depends(org_scope("REQUESTER", "APPROVER"))]
ApproveAccess = Annotated[Scope, Depends(org_scope("APPROVER"))]
AdminAccess = Annotated[Scope, Depends(org_scope("ADMIN"))]
UserId = Annotated[str | None, Query(min_length=1, max_length=128)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Recipient(StrictModel):
    id: UUID
    version: int
    userId: str | None
    channel: Literal["EMAIL", "SLACK"]
    maskedLabel: str
    available: bool
    linkedAccount: bool


class RecipientPage(StrictModel):
    items: list[Recipient]
    nextCursor: str | None


class SupportItem(StrictModel):
    userId: str
    courseId: str
    type: Kind | None
    lastActive: str | None
    gapDays: int | None
    otherCourseActive: bool
    available: bool
    excludedReason: (
        Literal[
            "COMPLETED",
            "ENDED",
            "RECENT",
            "REGULAR",
            "NOTICE_SENT",
            "NOTICE_OPEN",
            "NO_RECIPIENT",
            "CONSENT_REVOKED",
        ]
        | None
    )


class SupportPage(StrictModel):
    items: list[SupportItem]
    nextCursor: str | None


class Version(StrictModel):
    version: StrictInt = Field(ge=1)


class Queued(StrictModel):
    reportId: UUID
    version: int
    status: Literal["DRAFT", "PENDING", "APPROVED", "REJECTED", "SENT"]
    deliveryId: UUID


class Change(StrictModel):
    reportId: UUID
    version: int
    status: Literal["DRAFT", "PENDING", "APPROVED", "REJECTED", "SENT"]


class Reconcile(StrictModel):
    version: StrictInt = Field(ge=1)
    outcome: Literal["ACCEPTED", "FAILED"]
    evidenceRef: StrictStr = Field(min_length=1, max_length=128)

    @field_validator("evidenceRef")
    @classmethod
    def non_blank_evidence(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("evidenceRef must not be blank")
        if stripped.startswith(PRACTICE_PREFIX):
            raise ValueError("evidenceRef prefix is reserved")
        return stripped


class Attempt(StrictModel):
    attemptNo: int
    startedAt: str
    endedAt: str | None
    outcome: Literal["SENDING", "FAILED", "ACCEPTED", "UNKNOWN"]
    errorCode: str | None


class Delivery(StrictModel):
    id: UUID
    reportId: UUID
    state: Literal["QUEUED", "SENDING", "ACCEPTED", "FAILED", "UNKNOWN"]
    createdAt: str
    acceptedAt: str | None
    providerRef: str | None
    errorCode: str | None
    attempts: list[Attempt]
    practice: bool


@routes.get("/recipients", response_model=RecipientPage)
def recipients(
    scope: ReadAccess,
    userId: UserId = None,
    cursor_: str | None = Query(None, alias="cursor"),
    limit: Limit = 30,
):
    with read() as db:
        return list_recipients(db, scope, userId, cursor_, limit)


@routes.get("/support", response_model=SupportPage)
def support(
    scope: SupportAccess,
    batchId: UUID,
    weekStart: str,
    courseId: CourseId = None,
    type_: Annotated[Kind | None, Query(alias="type")] = None,
    available: bool | None = None,
    cursor_: str | None = Query(None, alias="cursor"),
    limit: Limit = 30,
):
    if courseId is not None:
        require_course(scope, courseId)
    window = Window(str(batchId), weekStart, courseId)
    seen = reach_of(scope)
    return listed(scope, window, seen, type_, available, cursor_, limit, clock.now())


@routes.post("/reports/{reportId}/send", status_code=202, response_model=Queued)
def send(
    reportId: UUID,
    body: Version,
    scope: ApproveAccess,
    idempotency_key: UUID = Header(),
):
    now = clock.now()
    operation = f"POST /api/v1/orgs/{scope.orgId}/reports/{reportId}/send"
    with transaction() as tx:

        def action() -> tuple[int, dict]:
            return 202, queue_in_tx(tx, scope, reportId, body.version, now)

        code, result = execute_once(
            tx,
            scope.actor.id,
            idempotency_key,
            operation,
            body.model_dump(),
            now,
            action,
        )
    return JSONResponse(result, code)


@routes.get("/deliveries/{deliveryId}", response_model=Delivery)
def delivery(deliveryId: UUID, scope: OneAccess):
    with read() as db:
        return get_delivery(db, scope, deliveryId)


@routes.post("/deliveries/{deliveryId}/retry", status_code=202, response_model=Queued)
def retry(
    deliveryId: UUID,
    body: Version,
    scope: ApproveAccess,
    idempotency_key: UUID = Header(),
):
    now = clock.now()
    operation = f"POST /api/v1/orgs/{scope.orgId}/deliveries/{deliveryId}/retry"
    with transaction() as tx:

        def action() -> tuple[int, dict]:
            return 202, retry_in_tx(tx, scope, deliveryId, body.version, now)

        code, result = execute_once(
            tx,
            scope.actor.id,
            idempotency_key,
            operation,
            body.model_dump(),
            now,
            action,
        )
    return JSONResponse(result, code)


@routes.post(
    "/deliveries/{deliveryId}/reconcile", status_code=200, response_model=Change
)
def reconcile(
    deliveryId: UUID,
    body: Reconcile,
    scope: AdminAccess,
    idempotency_key: UUID = Header(),
):
    now = clock.now()
    operation = f"POST /api/v1/orgs/{scope.orgId}/deliveries/{deliveryId}/reconcile"
    with transaction() as tx:

        def action() -> tuple[int, dict]:
            return 200, reconcile_in_tx(
                tx,
                scope,
                deliveryId,
                body.version,
                body.outcome,
                body.evidenceRef,
                now,
            )

        code, result = execute_once(
            tx,
            scope.actor.id,
            idempotency_key,
            operation,
            body.model_dump(),
            now,
            action,
        )
    return JSONResponse(result, code)
