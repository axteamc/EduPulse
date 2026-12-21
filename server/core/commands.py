import hashlib
import json
from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Connection, text


def require_scope(db: Connection, actor: dict, org: str, roles: set[str]) -> None:
    if actor["role"] != "ADMIN" and actor["orgId"] != org:
        raise HTTPException(404, "NOT_FOUND")
    if not db.scalar(
        text("SELECT active FROM organizations WHERE id=:org"), {"org": org}
    ):
        raise HTTPException(404, "NOT_FOUND")
    if actor["role"] not in roles:
        raise HTTPException(403, "FORBIDDEN")


def execute_once(
    db: Connection,
    actor: UUID,
    key: UUID,
    operation: str,
    payload: dict,
    now: datetime,
    action: Callable[[], tuple[int, dict]],
) -> tuple[int, dict]:
    """Caller verifies scope and runs the action on the same transaction."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    args = dict(
        actor=actor,
        key=key,
        op=operation,
        now=now,
        digest=hashlib.sha256(canonical.encode()).hexdigest(),
    )
    # Roll back this whole command even if the caller handles a failed audit
    # and continues using the outer transaction.
    with db.begin_nested():
        locked = db.scalar(
            text("SELECT pg_try_advisory_xact_lock(hashtextextended(:name,0))"),
            {"name": f"{actor}/{key}"},
        )
        if not locked:
            raise HTTPException(409, "IN_PROGRESS")
        db.execute(
            text("""DELETE FROM commands WHERE actor_id=:actor AND request_key=:key
                           AND expires_at<=:now"""),
            args,
        )
        row = db.execute(
            text("""SELECT * FROM commands
                                 WHERE actor_id=:actor AND request_key=:key"""),
            args,
        ).first()
        if row:
            if row.operation != operation or row.input_hash != args["digest"]:
                raise HTTPException(409, "KEY_REUSED")
            return row.response_code, row.response_body
        code, body = action()
        db.execute(
            text("""INSERT INTO commands
            (actor_id,request_key,operation,input_hash,response_code,response_body,expires_at)
            VALUES (:actor,:key,:op,:digest,:code,CAST(:body AS jsonb),:expiry)"""),
            args
            | dict(code=code, body=json.dumps(body), expiry=now + timedelta(hours=24)),
        )
        return code, body
