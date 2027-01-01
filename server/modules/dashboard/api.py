"""홈 조회. 볼 수 있는 강의의 확인할 차시와 승인 대기 수만 읽는다."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from app.db import read
from app.deps import org_scope
from core.assignments import reach
from core.ports import Scope
from fastapi import APIRouter, Depends
from modules.analytics.exports import State, latest_week, overview
from modules.reports.drafts import count_pending
from pydantic import BaseModel, ConfigDict

routes = APIRouter(prefix="/api/v1/orgs/{orgId}")
Access = Annotated[Scope, Depends(org_scope("REQUESTER", "APPROVER"))]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class HomeLesson(Strict):
    courseId: str
    courseTitle: str
    lessonId: str
    title: str
    position: int
    judgment: Literal["CHECK_FIRST", "PROGRESS_CHANGE"]


class Home(Strict):
    weekStart: date | None
    batchId: UUID | None
    source: Literal["PROVIDED", "SIMULATED"] | None
    state: State
    selected: list[HomeLesson]
    pendingApprovals: int


@routes.get("/home", response_model=Home)
def home(scope: Access):
    with read() as db:
        seen = reach(db, scope)
        batch, week = latest_week(db, scope)
        state: State = "NO_DATA"
        selected: list[dict] = []
        if batch is not None and week is not None:
            state, selected = overview(db, scope, str(batch.id), week, seen.courses)
        return Home(
            weekStart=week,
            batchId=batch.id if batch else None,
            source=batch.source if batch else None,
            state=state,
            selected=[HomeLesson(**x) for x in selected],
            pendingApprovals=count_pending(db, scope),
        )
