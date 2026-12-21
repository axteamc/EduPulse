from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from core import append_audit, execute_once

NOW = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def db():
    # Compose-only fixture owner. The D0 HTTP role retains its original grants.
    engine = create_engine(
        "postgresql+psycopg://postgres:local-owner-only@db/edupulse_d0"
    )
    try:
        with engine.connect() as tx, tx.begin():
            yield tx
            tx.rollback()
    finally:
        engine.dispose()


@pytest.fixture
def command(db):
    actor = db.scalar(
        text("select id from accounts where org_id='O1' and role='REQUESTER'")
    )
    return actor, uuid4()


def invoke(db, command, action, path="/reports", now=NOW):
    return execute_once(db, *command, "POST " + path, {}, now, action)


def test_g1_path_only(db, command):
    assert invoke(db, command, lambda: (201, {})) == (201, {})
    with pytest.raises(HTTPException) as exc:
        invoke(db, command, lambda: pytest.fail("unexpected write"), "/other")
    assert (exc.value.status_code, exc.value.detail) == (409, "KEY_REUSED")


def test_t2_expires_at_24_hours(db, command):
    expiry = NOW + timedelta(hours=24)
    assert invoke(db, command, lambda: (201, {"v": 1})) == (201, {"v": 1})
    assert invoke(
        db,
        command,
        lambda: pytest.fail("early expiry"),
        now=expiry - timedelta(microseconds=1),
    ) == (201, {"v": 1})
    assert invoke(db, command, lambda: (201, {"v": 2}), now=expiry) == (201, {"v": 2})


@pytest.fixture
def report(db, command):
    params = dict(id=uuid4(), actor=command[0], course=str(uuid4()))
    db.execute(
        text("""INSERT INTO generations
        (org_id,id,batch_id,creator_id,week_start,course_id,recipient_id,recipient_version,facts,metric_version,state)
        VALUES ('O1',:id,md5('O1')::uuid,:actor,'2025-02-24',:course,md5('O1group')::uuid,1,'{}','v1','SUCCEEDED')"""),
        params,
    )
    db.execute(
        text("""INSERT INTO reports
        (org_id,id,generation_id,author_id,week_start,course_id,recipient_id,recipient_version,status,version,body)
        VALUES ('O1',:id,:id,:actor,'2025-02-24',:course,md5('O1group')::uuid,1,'DRAFT',1,'old')"""),
        params,
    )
    return dict(
        orgId="O1",
        reportId=params["id"],
        version=2,
        actorId=command[0],
        action="EDIT",
        beforeStatus="DRAFT",
        afterStatus="DRAFT",
        reason=None,
        recordedAt=NOW,
        requestId=uuid4(),
        bodyHash="a" * 64,
    )


def edit(db, event):
    db.execute(
        text("""UPDATE reports SET body='new',version=version+1
        WHERE org_id=:orgId AND id=:reportId"""),
        event,
    )
    append_audit(db, event)
    return 200, {"version": 2}


def effects(db, command, event):
    return tuple(
        db.execute(
            text("""SELECT body,version,
        (SELECT count(*) FROM report_audit_logs WHERE org_id=:orgId AND report_id=:reportId),
        (SELECT count(*) FROM commands WHERE actor_id=:actorId AND request_key=:key)
        FROM reports WHERE org_id=:orgId AND id=:reportId"""),
            event | {"key": command[1]},
        ).one()
    )


def fail_audit(db, command, report):
    with pytest.raises(IntegrityError) as exc:
        invoke(db, command, lambda: edit(db, report | {"version": 0}))
    assert exc.value.orig.diag.table_name == "report_audit_logs"


def test_t2_failed_audit_rolls_back(db, command, report):
    fail_audit(db, command, report)
    assert effects(db, command, report) == ("old", 1, 0, 0)


def test_g2_retry_after_failure(db, command, report):
    fail_audit(db, command, report)
    assert invoke(db, command, lambda: edit(db, report)) == (200, {"version": 2})
    assert invoke(db, command, lambda: pytest.fail("replayed write")) == (
        200,
        {"version": 2},
    )
    assert effects(db, command, report) == ("new", 2, 1, 1)
    row = db.execute(
        text("""SELECT actor_id,action,before_status,after_status,reason,recorded_at,request_id,body_hash
        FROM report_audit_logs WHERE org_id=:orgId AND report_id=:reportId AND version=2"""),
        report,
    ).one()
    assert tuple(row) == (
        command[0],
        "EDIT",
        "DRAFT",
        "DRAFT",
        None,
        NOW,
        report["requestId"],
        "a" * 64,
    )


def test_t3_report_scope_and_version(db, report):
    from core.ports import lock_report
    from .examples import scope
    from dataclasses import replace

    assert lock_report(db, scope, report["reportId"], 1)["body"] == "old"
    other = replace(scope, orgId="O2", actor=replace(scope.actor, orgId="O2"))
    for s, status in [(other, 404), (scope, 409)]:
        with pytest.raises(HTTPException) as exc:
            lock_report(db, s, report["reportId"], 2)
        assert exc.value.status_code == status
