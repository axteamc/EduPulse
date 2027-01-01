"""시연판(D0_MODE=demo) 전용 회원가입과 관리자 승인.

가입 신청은 active=false, pending=true 계정이다. 관리자가 승인하면 활성이 되고, 거절하면
지운다. active=false, pending=false는 정지한 계정이라 승인하거나 지울 수 없다.
"""

import logging
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from core.assignments import KST

from . import auth, clock
from .db import read, transaction
from .errors import DomainError

log = logging.getLogger("edupulse")
router = APIRouter(prefix="/api/v1/signups")
WINDOW, LIMIT = 60, 5
# 공개 주소라 승인 전 신청이 끝없이 쌓이지 않게 막는다.
MAX_WAITING = 100
# 세는 것과 넣는 것 사이에 다른 신청이 끼지 못하게 신청을 한 줄로 세운다.
QUEUE = text("SELECT pg_advisory_xact_lock(hashtextextended('signup-waiting',0))")
recent: dict[str, list[float]] = {}


class Signup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=254, pattern=r"^\s*[^@\s]+@[^@\s]+\.[^@\s]+\s*$")
    password: str = Field(min_length=8, max_length=256)
    orgId: str = Field(min_length=1, max_length=128)
    role: Literal["REQUESTER", "APPROVER"]


class Strict(BaseModel):
    """응답으로 내보낼 필드를 고정한다."""

    model_config = ConfigDict(extra="forbid")


class Organization(Strict):
    id: str
    name: str


class OrganizationList(Strict):
    items: list[Organization]


class Requested(Strict):
    state: Literal["PENDING"]


class Waiting(Strict):
    id: UUID
    email: str
    orgId: str
    role: Literal["REQUESTER", "APPROVER"]


class WaitingList(Strict):
    items: list[Waiting]


class Decided(Strict):
    id: UUID


def limited(host: str) -> None:
    """접속 주소마다 1분에 다섯 번까지 받는다. auth.guard 안에서 부른다."""
    now = auth.ticks()
    for key, times in list(recent.items()):
        if now - times[-1] >= WINDOW:
            del recent[key]
    times = [t for t in recent.get(host, []) if now - t < WINDOW]
    if len(times) >= LIMIT:
        wait = str(int(WINDOW + 1 - now + times[0]))
        raise DomainError(429, "RATE_LIMITED", headers={"Retry-After": wait})
    recent[host] = [*times, now]


def admin(request: Request) -> UUID:
    with read() as db:
        actor = auth.principal(db, request)
    if actor.role != "ADMIN":
        raise DomainError(403, "FORBIDDEN")
    return actor.id


@router.get("/organizations", response_model=OrganizationList)
def organizations() -> dict:
    with read() as db:
        rows = db.execute(
            text("SELECT id,name FROM organizations WHERE active ORDER BY id")
        )
        return {"items": [{"id": r.id, "name": r.name} for r in rows]}


@router.post("", status_code=201, response_model=Requested)
def request_account(data: Signup, request: Request) -> dict:
    with auth.guard:
        limited(request.client.host if request.client else "")
        password_hash = auth.hasher.hash(data.password)
    try:
        with transaction() as db:
            if not db.scalar(
                text("SELECT 1 FROM organizations WHERE id=:org AND active"),
                {"org": data.orgId},
            ):
                raise DomainError(422, "INVALID_INPUT", "orgId")
            db.execute(QUEUE)
            waiting = db.scalar(text("SELECT count(*) FROM accounts WHERE pending"))
            if (waiting or 0) >= MAX_WAITING:
                raise DomainError(429, "RATE_LIMITED", headers={"Retry-After": "3600"})
            db.execute(
                text("""INSERT INTO accounts
                    (id,org_id,email,password_hash,role,active,pending)
                    VALUES (:id,:org,:email,:hash,:role,false,true)"""),
                {
                    "id": uuid4(),
                    "org": data.orgId,
                    "email": data.email.strip().lower(),
                    "hash": password_hash,
                    "role": data.role,
                },
            )
    except IntegrityError as error:
        # 이메일이 겹친 것만 사용자가 고칠 수 있다. 다른 제약 위반은 서버 오류로 남긴다.
        diag = getattr(error.orig, "diag", None)
        if diag is None or diag.constraint_name != "account_login":
            raise
        raise DomainError(409, "EMAIL_EXISTS", "email") from None
    return {"state": "PENDING"}


@router.get("", response_model=WaitingList)
def waiting_accounts(request: Request) -> dict:
    admin(request)
    with read() as db:
        rows = db.execute(
            text("""SELECT id,email,org_id,role FROM accounts
                WHERE pending ORDER BY lower(email)""")
        )
        return {
            "items": [
                {"id": r.id, "email": r.email, "orgId": r.org_id, "role": r.role}
                for r in rows
            ]
        }


PENDING = text("SELECT role FROM accounts WHERE id=:id AND pending FOR UPDATE")
# 시연판에는 배정을 넣는 운영자가 없어, 승인한 교육자는 바로 보고 담당이 된다.
ASSIGN = text(
    """INSERT INTO course_assignments (org_id,id,account_id,start_on)
    SELECT org_id,:new,id,:today FROM accounts WHERE id=:id"""
)
ACTIVATE = text(
    "UPDATE accounts SET active=true,pending=false WHERE id=:id AND pending"
)
DISCARD = text("DELETE FROM accounts WHERE id=:id AND pending")


def assign(db: Connection, account_id: UUID) -> None:
    today = clock.now().astimezone(KST).date()
    db.execute(ASSIGN, {"id": account_id, "new": uuid4(), "today": today})


@router.post("/{accountId}/approve", response_model=Decided)
def approve(accountId: UUID, request: Request) -> dict:
    actor = admin(request)
    with transaction() as db:
        role = db.scalar(PENDING, {"id": accountId})
        # 이미 처리한 신청, 정지한 계정, 없는 계정은 같은 404다.
        if role is None:
            raise DomainError(404, "NOT_FOUND")
        # DB는 승인을 기다리는 교육자의 배정만 받는다. 계정을 켜기 전에 넣는다.
        if role == "REQUESTER":
            assign(db, accountId)
        if db.execute(ACTIVATE, {"id": accountId}).rowcount != 1:
            raise DomainError(404, "NOT_FOUND")
    log.info("signup approved account=%s by=%s", accountId, actor)
    return {"id": accountId}


@router.post("/{accountId}/reject", response_model=Decided)
def reject(accountId: UUID, request: Request) -> dict:
    actor = admin(request)
    with transaction() as db:
        if db.execute(DISCARD, {"id": accountId}).rowcount != 1:
            raise DomainError(404, "NOT_FOUND")
    log.info("signup rejected account=%s by=%s", accountId, actor)
    return {"id": accountId}
