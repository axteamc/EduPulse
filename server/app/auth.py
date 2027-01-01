"""로그인과 토큰 검증(D0.2에서 옮김). 키와 로그인 실패 계수는 프로세스 하나에 산다."""

from datetime import timedelta
from threading import Lock
from time import monotonic
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from core.ports import Actor

from . import clock
from .db import read
from .errors import DomainError
from .settings import settings

ISSUER, AUDIENCE, TTL = "edupulse-d0", "api", timedelta(minutes=15)
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
hasher = PasswordHasher()
dummy = hasher.hash(str(uuid4()))
failures: dict[tuple[str, str], list[float]] = {}
guard = Lock()
router = APIRouter()


def ticks() -> float:
    """로그인 제한용 단조 시계. 시험에서 바꿔 끼운다."""
    return monotonic()


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=256)


def account(db: Connection, *, email: str | None = None, uid: UUID | None = None):
    args: dict[str, object] = {"value": email if email is not None else uid}
    predicate = "lower(a.email)=:value" if email is not None else "a.id=:value"
    return db.execute(
        text(
            "SELECT a.id,a.org_id,a.role,a.password_hash FROM accounts a "
            "LEFT JOIN organizations o ON o.id=a.org_id WHERE "
            + predicate
            + " AND a.active AND (a.org_id IS NULL OR o.active)"
        ),
        args,
    ).first()


def waits_approval(email: str, password: str) -> bool:
    """시연판에서 비밀번호까지 맞은 가입 신청인지 본다. 정지한 계정은 아니다."""
    with read() as db:
        known = db.scalar(
            text(
                "SELECT password_hash FROM accounts WHERE lower(email)=:e AND pending"
            ),
            {"e": email},
        )
    try:
        return bool(known) and hasher.verify(known, password)
    except VerifyMismatchError:
        return False


def public(row) -> dict:
    return {"id": row.id, "orgId": row.org_id, "role": row.role}


@router.post("/api/v1/auth/login")
def login(data: Login, request: Request) -> dict:
    email = data.email.strip().lower()
    bucket = (email, request.client.host if request.client else "")
    with guard:
        start = ticks()
        recent = [t for t in failures.get(bucket, []) if start - t < 60]
        if len(recent) >= 5:
            wait = str(int(61 - start + recent[0]))
            raise DomainError(429, "RATE_LIMITED", headers={"Retry-After": wait})
        with read() as db:
            row = account(db, email=email)
        try:
            hasher.verify(row.password_hash if row else dummy, data.password)
        except VerifyMismatchError:
            row = None
        if not row:
            if settings().mode == "demo" and waits_approval(email, data.password):
                raise DomainError(403, "ACCOUNT_PENDING")
            failures[bucket] = recent + [start]
            raise DomainError(401, "INVALID_CREDENTIALS")
        failures.pop(bucket, None)
    return issue(row)


def issue(row) -> dict:
    """확인을 마친 계정의 로그인 응답."""
    # PyJWT가 exp·nbf를 실제 시각으로 검사하므로 토큰만은 업무 시계가 아닌 실제 시계를 쓴다.
    issued = clock.SystemClock().now().replace(microsecond=0)
    expires = issued + TTL
    claims = {"sub": str(row.id), "iss": ISSUER, "aud": AUDIENCE}
    token = jwt.encode(claims | {"nbf": issued, "exp": expires}, key, "RS256")
    return {"accessToken": token, "expiresAt": expires, "account": public(row)}


def principal(db: Connection, request: Request) -> Actor:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        raise DomainError(401, "INVALID_TOKEN")
    try:
        claims = jwt.decode(
            token,
            key.public_key(),
            algorithms=["RS256"],
            issuer=ISSUER,
            audience=AUDIENCE,
            options={"require": ["sub", "nbf", "exp"]},
        )
        uid = UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError):
        raise DomainError(401, "INVALID_TOKEN") from None
    row = account(db, uid=uid)
    if not row:
        raise DomainError(401, "INVALID_TOKEN")
    return Actor(row.id, row.org_id, row.role)


@router.get("/api/v1/me")
def me(request: Request) -> dict:
    with read() as db:
        actor = principal(db, request)
    return {"id": actor.id, "orgId": actor.orgId, "role": actor.role}
