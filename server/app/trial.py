"""시연판(D0_MODE=demo) 전용 체험 입장. 링크에 든 코드가 맞으면 정해진 계정으로 들어간다.

가상 자료만 있는 두 계정만 열 수 있고, TRIAL_CODE가 없으면 길 자체가 닫힌다.
"""

import os
from hmac import compare_digest
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from . import auth
from .db import read
from .errors import DomainError

router = APIRouter()
MIN_CODE = 16
WINDOW, LIMIT = 60, 20
ACCOUNTS = {"REQUESTER": "r1@example.test", "APPROVER": "p1@example.test"}
recent: dict[str, list[float]] = {}


class Enter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=256)
    role: Literal["REQUESTER", "APPROVER"]


def limited(host: str) -> None:
    """접속 주소마다 1분에 스무 번까지 받는다. auth.guard 안에서 부른다."""
    now = auth.ticks()
    for key, times in list(recent.items()):
        if now - times[-1] >= WINDOW:
            del recent[key]
    times = [t for t in recent.get(host, []) if now - t < WINDOW]
    if len(times) >= LIMIT:
        wait = str(int(WINDOW + 1 - now + times[0]))
        raise DomainError(429, "RATE_LIMITED", headers={"Retry-After": wait})
    recent[host] = [*times, now]


@router.post("/api/v1/trial")
def enter(data: Enter, request: Request) -> dict:
    with auth.guard:
        limited(request.client.host if request.client else "")
    code = os.environ.get("TRIAL_CODE", "")
    if len(code) < MIN_CODE or not compare_digest(data.code.encode(), code.encode()):
        raise DomainError(401, "INVALID_CREDENTIALS")
    with read() as db:
        row = auth.account(db, email=ACCOUNTS[data.role])
    if row is None or row.role != data.role:
        raise DomainError(401, "INVALID_CREDENTIALS")
    return auth.issue(row)
