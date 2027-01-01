"""강의 배정 조회. 교육자는 본인 행, 승인자와 시스템 관리자는 기관의 행을 본다."""

from datetime import date
from typing import Annotated
from uuid import UUID

from core.ports import Scope
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from . import cursor
from .db import read
from .deps import Limit, org_scope
from .errors import DomainError

router = APIRouter(prefix="/api/v1/orgs/{orgId}")
Access = Annotated[Scope, Depends(org_scope("REQUESTER", "APPROVER", "ADMIN"))]
LIST = text(
    """SELECT id,account_id,course_id,start_on,end_on FROM course_assignments
    WHERE org_id=:org AND (CAST(:actor AS uuid) IS NULL OR account_id=:actor)
    AND (CAST(:day AS date) IS NULL OR (start_on,id)>(:day,CAST(:after AS uuid)))
    ORDER BY start_on,id LIMIT :n"""
)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Assignment(Strict):
    id: UUID
    accountId: UUID
    courseId: str | None
    startOn: date
    endOn: date | None


class AssignmentPage(Strict):
    items: list[Assignment]
    nextCursor: str | None


@router.get("/assignments", response_model=AssignmentPage)
def assignments(
    scope: Access,
    cursor_: str | None = Query(None, alias="cursor"),
    limit: Limit = 30,
):
    own = scope.actor.id if scope.actor.role == "REQUESTER" else None
    filters = {"account": own}
    args: dict[str, str | date | UUID | None] = {
        "org": scope.orgId,
        "actor": own,
        "day": None,
        "after": None,
    }
    if cursor_ is not None:
        last = cursor.decode(cursor_, "assignments", scope.orgId, filters)
        try:
            args["day"], args["after"] = date.fromisoformat(last[0]), UUID(last[1])
        except (IndexError, TypeError, ValueError):
            raise DomainError(422, "INVALID_CURSOR", "cursor") from None
    with read() as db:
        rows = db.execute(LIST, args | {"n": limit + 1}).all()
    more = None
    if len(rows) > limit:
        tail = rows[limit - 1]
        last = [tail.start_on.isoformat(), str(tail.id)]
        more = cursor.encode("assignments", scope.orgId, filters, last)
    items = [
        Assignment(
            id=r.id,
            accountId=r.account_id,
            courseId=r.course_id,
            startOn=r.start_on,
            endOn=r.end_on,
        )
        for r in rows[:limit]
    ]
    return AssignmentPage(items=items, nextCursor=more)
