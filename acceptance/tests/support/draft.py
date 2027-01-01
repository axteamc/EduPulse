from datetime import UTC, datetime
import hashlib
from uuid import UUID, uuid4

import pytest
from app import clock
from app.auth import hasher
from fastapi.testclient import TestClient
from main import app
from sqlalchemy import create_engine, text

from tests.support.http import PASSWORD

OWNER_URL = "postgresql+psycopg://postgres:local-owner-only@db/edupulse_d0"
WEEK_START = "2025-02-17"
FIXED_NOW = datetime(2025, 3, 2, 15, 0, tzinfo=UTC)  # 2025-03-03 00:00 KST


@pytest.fixture(scope="module")
def owner():
    eng = create_engine(OWNER_URL, pool_pre_ping=True)
    yield eng
    eng.dispose()


@pytest.fixture
def fixed_clock(monkeypatch):
    fc = clock.FixedClock(FIXED_NOW)
    monkeypatch.setattr(clock, "CLOCK", fc)
    return fc


@pytest.fixture
def client(fixed_clock):
    with TestClient(app) as c:
        yield c


def _account_id(owner, email: str) -> UUID:
    with owner.connect() as db:
        val = db.scalar(
            text("SELECT id FROM accounts WHERE email=:email"), {"email": email}
        )
    assert val is not None
    return val


def _ensure_account(owner, prefix: str, org: str, role: str) -> tuple[UUID, str]:
    email = f"{prefix}@example.test"
    with owner.begin() as db:
        existing = db.scalar(
            text("SELECT id FROM accounts WHERE email=:email"), {"email": email}
        )
        if existing is not None:
            db.execute(
                text(
                    "UPDATE accounts SET org_id=:org, role=:role, active=true "
                    "WHERE id=:id"
                ),
                {"org": org, "role": role, "id": existing},
            )
            return existing, prefix
        uid = uuid4()
        db.execute(
            text(
                """INSERT INTO accounts (id, org_id, email, password_hash, role, active)
                VALUES (:id, :org, :email, :pw, :role, true)"""
            ),
            {
                "id": uid,
                "org": org,
                "email": email,
                "pw": hasher.hash(PASSWORD),
                "role": role,
            },
        )
        if role == "REQUESTER":
            db.execute(
                text(
                    """INSERT INTO course_assignments (org_id, id, account_id, start_on)
                    VALUES (:org, :id, :id, '2020-01-01')"""
                ),
                {"org": org, "id": uid},
            )
    return uid, prefix


def _sample_facts(batch_id: UUID, course_id: str | None = None) -> dict:
    return {
        "batchId": str(batch_id),
        "weekStart": WEEK_START,
        "courseId": course_id,
        "metrics": {
            "observed": 4,
            "active": 1,
            "activeRate": 25.0,
            "sessions": 2,
            "meanMinutes": 30.0,
            "progressPairs": 1,
            "meanProgress": 20.0,
            "watch": 2,
            "high": 1,
            "stalled": 0,
            "riskTotal": 3,
        },
        "personal": None,
        "metricVersion": "v1",
        "rendererVersion": "v1",
    }


def _seed_draft_report(
    owner,
    *,
    org: str = "O1",
    author_email: str | None = None,
    course_id: str | None = None,
    channel: str = "EMAIL",
    body: str = "## 요약\n학습 흐름을 점검했습니다.\n\n## 관찰\n주간 활동이 감소했습니다.\n\n## 권장 행동\n다음 학습 일정을 함께 확인해 주세요.",
    batch_id: UUID | None = None,
    recipient_id: UUID | None = None,
) -> dict:
    """실제 PostgreSQL에 격리된 batch·recipient·generation·DRAFT v1 report를 생성한다."""
    creator_email = author_email or (
        "r1@example.test" if org == "O1" else "r2@example.test"
    )
    author_id = _account_id(owner, creator_email)
    create_batch = batch_id is None
    create_recipient = recipient_id is None
    batch_id = batch_id or uuid4()
    recipient_id = recipient_id or uuid4()
    gen_id = uuid4()
    report_id = uuid4()
    facts = _sample_facts(batch_id, course_id=course_id)
    body_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()

    with owner.begin() as db:
        if create_batch:
            db.execute(
                text(
                    """INSERT INTO batches
                    (org_id, id, creator_id, file_hash, date_from, date_until,
                     unit, rule_version, state, created_at, finished_at)
                    VALUES (:org, :id, :creator, :fhash, '2025-01-01', '2025-03-03',
                            'PERCENT', 'v1', 'SUCCEEDED', :now, :now)"""
                ),
                {
                    "org": org,
                    "id": batch_id,
                    "creator": author_id,
                    "fhash": hashlib.sha256(str(batch_id).encode()).hexdigest(),
                    "now": FIXED_NOW,
                },
            )
        if create_recipient:
            db.execute(
                text(
                    """INSERT INTO recipients
                    (org_id, id, user_id, channel, masked_label, secret_ref,
                     version, active, consent_at, revoked_at)
                    VALUES (:org, :id, NULL, :channel, :label, :ref, 1, true, :now, NULL)"""
                ),
                {
                    "org": org,
                    "id": recipient_id,
                    "channel": channel,
                    "label": f"o***@{org.lower()}.test",
                    "ref": f"secret://b21/{recipient_id}",
                    "now": FIXED_NOW,
                },
            )
        import json

        db.execute(
            text(
                """INSERT INTO generations
                (org_id, kind, id, batch_id, creator_id, week_start, course_id,
                 recipient_id, recipient_version, facts, metric_version,
                 state, created_at, finished_at)
                VALUES (:org,'ORG_SUMMARY', :id, :batch_id, :creator, :week_start, :course_id,
                        :rid, 1, CAST(:facts AS jsonb), 'v1', 'SUCCEEDED', :now, :now)"""
            ),
            {
                "org": org,
                "id": gen_id,
                "batch_id": batch_id,
                "creator": author_id,
                "week_start": WEEK_START,
                "course_id": course_id,
                "rid": recipient_id,
                "facts": json.dumps(facts, ensure_ascii=False),
                "now": FIXED_NOW,
            },
        )
        db.execute(
            text(
                """INSERT INTO reports
                (org_id, kind, id, generation_id, parent_id, author_id,
                 week_start, course_id, recipient_id, recipient_version,
                 status, version, body, created_at, updated_at)
                VALUES (:org,'ORG_SUMMARY', :id, :gen_id, NULL, :author_id,
                        :week_start, :course_id, :rid, 1,
                        'DRAFT', 1, :body, :now, :now)"""
            ),
            {
                "org": org,
                "id": report_id,
                "gen_id": gen_id,
                "author_id": author_id,
                "week_start": WEEK_START,
                "course_id": course_id,
                "rid": recipient_id,
                "body": body,
                "now": FIXED_NOW,
            },
        )
        db.execute(
            text(
                """INSERT INTO report_audit_logs
                (org_id, report_id, version, actor_id, action,
                 before_status, after_status, reason, request_id, body_hash, recorded_at)
                VALUES (:org, :rid, 1, :actor, 'CREATE',
                        NULL, 'DRAFT', NULL, :req, :bhash, :now)"""
            ),
            {
                "org": org,
                "rid": report_id,
                "actor": author_id,
                "req": uuid4(),
                "bhash": body_hash,
                "now": FIXED_NOW,
            },
        )

    return {
        "org": org,
        "batch_id": batch_id,
        "recipient_id": recipient_id,
        "generation_id": gen_id,
        "report_id": report_id,
        "author_id": author_id,
        "facts": facts,
        "body": body,
        "channel": channel,
    }
