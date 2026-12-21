"""Local D0 mock server. Keys and login counters live for one process."""

import os
from datetime import UTC, datetime, timedelta
from threading import Lock
from time import monotonic
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, create_engine, text

from core import execute_once, require_scope

if os.environ.get("D0_MODE") != "local":
    raise RuntimeError("Local D0 only")
engine = create_engine(
    "postgresql+psycopg://d0_api:local-api-only@db/edupulse_d0", pool_pre_ping=True
)
app = FastAPI(openapi_url=None)
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
hasher = PasswordHasher()
dummy = hasher.hash(str(uuid4()))
failures: dict[tuple[str, str], list[float]] = {}
guard = Lock()


def command_time() -> datetime:
    return datetime.now(UTC)


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class Sample(BaseModel):
    model_config = ConfigDict(extra="forbid")
    userId: str
    courseId: str


@app.middleware("http")
async def trace(request: Request, call_next):
    request.state.trace_id = str(uuid4())
    if request.method == "POST" and request.url.path.startswith("/_d0/"):
        try:
            request.state.trace_id = str(
                UUID(request.headers.get("Idempotency-Key", ""))
            )
        except ValueError:
            pass
    response = await call_next(request)
    response.headers["X-Request-Id"] = request.state.trace_id
    return response


@app.exception_handler(HTTPException)
async def problem(request: Request, exc: HTTPException):
    return JSONResponse(
        dict(
            code=exc.detail,
            message=exc.detail,
            field=None,
            requestId=request.state.trace_id,
        ),
        exc.status_code,
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def invalid(request: Request, exc: RequestValidationError):
    return await problem(request, HTTPException(422, "INVALID_INPUT"))


def account(db: Connection, *, email: str | None = None, uid: UUID | None = None):
    predicate = "lower(a.email)=:email" if email is not None else "a.id=:uid"
    return db.execute(
        text(f"""SELECT a.id,a.org_id,a.role,a.password_hash FROM accounts a
        LEFT JOIN organizations o ON o.id=a.org_id WHERE {predicate}
        AND a.active AND (a.org_id IS NULL OR o.active)"""),
        dict(email=email, uid=uid),
    ).first()


def public(row):
    return dict(id=row.id, orgId=row.org_id, role=row.role)


@app.post("/api/v1/auth/login")
def login(data: Login, request: Request):
    email = data.email.strip().lower()
    bucket = (email, request.client.host if request.client else "")
    with guard:
        start = monotonic()
        recent = [t for t in failures.get(bucket, []) if start - t < 60]
        if len(recent) >= 5:
            raise HTTPException(
                429,
                "RATE_LIMITED",
                headers={"Retry-After": str(int(61 - start + recent[0]))},
            )
        with engine.connect() as db:
            row = account(db, email=email)
        try:
            hasher.verify(row.password_hash if row else dummy, data.password)
        except VerifyMismatchError:
            row = None
        if not row:
            failures[bucket] = recent + [start]
            raise HTTPException(401, "INVALID_CREDENTIALS")
        failures.pop(bucket, None)
    now = datetime.now(UTC).replace(microsecond=0)
    expires = now + timedelta(minutes=15)
    token = jwt.encode(
        dict(sub=str(row.id), iss="edupulse-d0", aud="api", nbf=now, exp=expires),
        key,
        algorithm="RS256",
    )
    return dict(accessToken=token, expiresAt=expires, account=public(row))


def principal(db: Connection, request: Request):
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        raise HTTPException(401, "INVALID_TOKEN")
    try:
        claims = jwt.decode(
            token,
            key.public_key(),
            algorithms=["RS256"],
            issuer="edupulse-d0",
            audience="api",
            options={"require": ["sub", "nbf", "exp"]},
        )
        uid = UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError):
        raise HTTPException(401, "INVALID_TOKEN") from None
    row = account(db, uid=uid)
    if not row:
        raise HTTPException(401, "INVALID_TOKEN")
    return public(row)


@app.get("/api/v1/me")
def me(request: Request):
    with engine.connect() as db:
        return principal(db, request)


@app.post("/_d0/orgs/{org}/tickets")
def sample(request: Request, org: str, data: Sample, idempotency_key: UUID = Header()):
    with engine.begin() as db:
        actor = principal(db, request)
        require_scope(db, actor, org, {"REQUESTER"})

        def issue():
            if not db.scalar(
                text("""SELECT 1 FROM events WHERE org_id=:org
                    AND user_id=:userId AND course_id=:courseId"""),
                data.model_dump() | {"org": org},
            ):
                raise HTTPException(404, "NOT_FOUND")
            return 202, {"id": str(uuid4())}

        code, body = execute_once(
            db,
            actor["id"],
            idempotency_key,
            request.url.path,
            data.model_dump(),
            command_time(),
            issue,
        )
        return JSONResponse(body, code)
