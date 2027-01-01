"""EduPulse API 조립. D0 표본 경로(/_d0)는 로컬 모드에서 멱등 처리를 시험하는 데만 쓴다."""

import os
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from app.settings import RUN_MODES

MODE = os.environ.get("D0_MODE")
if MODE not in RUN_MODES:
    raise RuntimeError("Local D0 only")

from app.auth import key as key  # noqa: E402 - 모드 확인 뒤에 불러온다
from app.db import engine as engine  # noqa: E402
from app.db import transaction  # noqa: E402
from app.assignments import router as assignments  # noqa: E402
from app.deps import org_scope  # noqa: E402
from app.errors import DomainError  # noqa: E402
from app.factory import create_app  # noqa: E402
from app.signup import router as signup  # noqa: E402
from app.trial import router as trial  # noqa: E402
from core import execute_once  # noqa: E402
from core.ports import Scope, production_modules  # noqa: E402
from modules.dashboard.api import routes as home  # noqa: E402
from modules.monitoring.api import routes as monitoring  # noqa: E402

d0 = APIRouter()


def command_time() -> datetime:
    return datetime.now(UTC)


class Sample(BaseModel):
    model_config = ConfigDict(extra="forbid")
    userId: str
    courseId: str


@d0.post("/_d0/orgs/{orgId}/tickets")
def sample(
    data: Sample,
    idempotency_key: UUID = Header(),
    scope: Scope = Depends(org_scope("REQUESTER")),
):
    with transaction() as db:

        def issue():
            if not db.scalar(
                text("""SELECT 1 FROM events WHERE org_id=:org
                    AND user_id=:userId AND course_id=:courseId"""),
                data.model_dump() | {"org": scope.orgId},
            ):
                raise DomainError(404, "NOT_FOUND")
            return 202, {"id": str(uuid4())}

        code, body = execute_once(
            db,
            scope.actor.id,
            idempotency_key,
            f"/_d0/orgs/{scope.orgId}/tickets",
            data.model_dump(),
            command_time(),
            issue,
        )
        return JSONResponse(body, code)


# 배포 조립 준비 검사: A·B·C 실제 포트가 모두 있어야 앱을 만든다(PROJECT §3).
ports = production_modules()
routers = [
    ports["A"].router(),
    ports["B"].router(),
    ports["C"].router(),
    monitoring,
    assignments,
    home,
]
app = create_app([*([d0] if MODE == "local" else [signup, trial]), *routers])
