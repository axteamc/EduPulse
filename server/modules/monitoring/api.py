"""The C2.2 HTTP read endpoints."""

import json
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from app.db import read
from app.deps import Limit, org_scope, report_filter_scope
from core.ports import Scope
from fastapi import APIRouter, Depends, Query, Response
from modules.delivery.recovery import MAX_ATTEMPTS
from pydantic import BaseModel, ConfigDict, WithJsonSchema

from . import queries
from .queries import Period

routes = APIRouter(prefix="/api/v1/orgs/{orgId}")
AuditAccess = Annotated[
    Scope, Depends(report_filter_scope("REQUESTER", "APPROVER", "ADMIN"))
]
AdminAccess = Annotated[Scope, Depends(org_scope("ADMIN"))]
ReportStatus = Literal["DRAFT", "PENDING", "APPROVED", "REJECTED", "SENT"]
Usd = Annotated[Decimal, WithJsonSchema({"type": "number", "minimum": 0})]


def _numeric_json(value: object) -> str:
    """Serialize validated DTOs without a floating-point conversion."""
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, UUID):
        return json.dumps(str(value))
    if isinstance(value, dict):
        return (
            "{"
            + ",".join(
                f"{json.dumps(key)}:{_numeric_json(item)}"
                for key, item in value.items()
            )
            + "}"
        )
    if isinstance(value, list):
        return "[" + ",".join(_numeric_json(item) for item in value) + "]"
    return json.dumps(value)


def _exact_response(model: BaseModel) -> Response:
    return Response(
        _numeric_json(model.model_dump()),
        media_type="application/json",
        headers={"Cache-Control": "no-store"},
    )


class Audit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reportId: UUID
    version: int
    actorId: UUID | None
    action: str
    beforeStatus: ReportStatus | None
    afterStatus: ReportStatus
    reason: str | None
    recordedAt: str
    requestId: UUID
    bodyHash: str


class Call(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    generationId: UUID | None
    analysisId: UUID | None
    requestId: UUID
    provider: str
    model: str
    templateVersion: str
    safeInput: str | None
    safeOutput: str | None
    purgedAt: str | None
    tokensIn: int | None
    tokensOut: int | None
    priceIn: Usd | None
    priceOut: Usd | None
    costUsd: Usd | None
    startedAt: str
    latencyMs: int | None
    result: Literal["STARTED", "OK", "ERROR", "TIMEOUT", "INVALID"]
    errorCode: str | None


class AuditPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[Audit]
    nextCursor: str | None


class CallPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[Call]
    nextCursor: str | None


class AuditSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    records: int
    accepted: int
    rejected: int
    retried: int
    exhausted: int
    unresolved: int
    unresolvedReportId: UUID | None


class Usage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    calls: int
    knownCostUsd: Usd
    unknownCostCount: int


@routes.get("/audit", response_model=AuditPage, operation_id="audit")
def audit(
    scope: AuditAccess,
    response: Response,
    start: Annotated[str, Query(alias="from")],
    until: str,
    reportId: UUID | None = None,
    after: Annotated[str | None, Query(alias="cursor")] = None,
    limit: Limit = 30,
):
    period = Period.parse(start, until)
    response.headers["Cache-Control"] = "no-store"
    with read() as db:
        return queries.history(db, scope, period, reportId, after, limit)


@routes.get("/audit/summary", response_model=AuditSummary, operation_id="auditSummary")
def audit_summary(
    scope: AuditAccess,
    response: Response,
    start: Annotated[str, Query(alias="from")],
    until: str,
    reportId: UUID | None = None,
):
    period = Period.parse(start, until)
    response.headers["Cache-Control"] = "no-store"
    with read() as db:
        return queries.summary(db, scope, period, reportId, MAX_ATTEMPTS)


@routes.get("/llm-calls", response_model=CallPage, operation_id="calls")
def calls(
    scope: AdminAccess,
    start: Annotated[str, Query(alias="from")],
    until: str,
    generationId: UUID | None = None,
    after: Annotated[str | None, Query(alias="cursor")] = None,
    limit: Limit = 30,
):
    period = Period.parse(start, until)
    with read() as db:
        page = CallPage.model_validate(
            queries.calls(db, scope, period, generationId, after, limit)
        )
    return _exact_response(page)


@routes.get("/llm-usage", response_model=Usage, operation_id="usage")
def usage(
    scope: AdminAccess,
    start: Annotated[str, Query(alias="from")],
    until: str,
):
    period = Period.parse(start, until)
    with read() as db:
        total = Usage.model_validate(queries.usage(db, scope, period))
    return _exact_response(total)
