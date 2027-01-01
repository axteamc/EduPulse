from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from app import clock
from fastapi.testclient import TestClient
from main import app
from sqlalchemy import create_engine, text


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


def _make_batch_with_events(
    owner,
    *,
    org: str = "O1",
    events: list[tuple[str, str, str | None, datetime, str, Decimal | None]],
    state: str = "SUCCEEDED",
) -> UUID:
    creator = _account_id(
        owner, "r1@example.test" if org == "O1" else "r2@example.test"
    )
    batch_id = uuid4()
    with owner.begin() as db:
        db.execute(
            text(
                """INSERT INTO batches
                (org_id, id, creator_id, file_hash, date_from, date_until,
                 unit, rule_version, state, created_at, finished_at)
                VALUES (:org, :id, :creator, :fhash, '2025-01-01', '2025-03-03',
                        'PERCENT', 'v1', :state, :now, :now)"""
            ),
            {
                "org": org,
                "id": batch_id,
                "creator": creator,
                "fhash": uuid4().hex + uuid4().hex,
                "state": state,
                "now": FIXED_NOW,
            },
        )
        for idx, (eid, uid, cid, at, name, rate) in enumerate(events, start=1):
            db.execute(
                text(
                    """INSERT INTO import_rows
                    (org_id, batch_id, row_no, disposition, row_hash)
                    VALUES (:org, :batch, :row_no, 'ACCEPTED', :rhash)"""
                ),
                {
                    "org": org,
                    "batch": batch_id,
                    "row_no": idx,
                    "rhash": f"{idx:064d}",
                },
            )
            db.execute(
                text(
                    """INSERT INTO events
                    (org_id, batch_id, event_id, row_no, event_time, event_name,
                     user_id, course_id, progress_rate, eligible)
                    VALUES (:org, :batch, :eid, :row_no, :at, :name,
                            :uid, :cid, :rate, true)"""
                ),
                {
                    "org": org,
                    "batch": batch_id,
                    "eid": eid,
                    "row_no": idx,
                    "at": at,
                    "name": name,
                    "uid": uid,
                    "cid": cid,
                    "rate": rate,
                },
            )
    return batch_id


def _make_recipient(
    owner,
    *,
    org: str = "O1",
    user_id: str | None = None,
    channel: str = "EMAIL",
    masked_label: str = "org-mail@***",
    secret_ref: str | None = None,
    version: int = 1,
    active: bool = True,
    revoked_at: datetime | None = None,
) -> UUID:
    rid = uuid4()
    with owner.begin() as db:
        db.execute(
            text(
                """INSERT INTO recipients
                (org_id, id, user_id, channel, masked_label, secret_ref,
                 version, active, consent_at, revoked_at)
                VALUES (:org, :id, :user_id, :channel, :label, :secret,
                        :version, :active, :consent_at, :revoked_at)"""
            ),
            {
                "org": org,
                "id": rid,
                "user_id": user_id,
                "channel": channel,
                "label": masked_label,
                "secret": secret_ref or f"secret/{org}/{rid}/raw@example.test",
                "version": version,
                "active": active,
                "consent_at": FIXED_NOW,
                "revoked_at": revoked_at,
            },
        )
    return rid
