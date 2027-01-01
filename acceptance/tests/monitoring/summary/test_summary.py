"""감사 이력 합계(auditSummary). 같은 조건의 이력 목록과 건수가 맞는지 실제 DB로 확인한다."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from main import app
from sqlalchemy import create_engine, text

from tests.support.draft import _ensure_account, _seed_draft_report
from tests.support.effects import unchanged_database
from tests.support.http import assert_contract, assert_error, auth

OWNER_URL = "postgresql+psycopg://postgres:local-owner-only@db/edupulse_d0"
HOUR = timedelta(hours=1)


@pytest.fixture(scope="module")
def owner():
    eng = create_engine(OWNER_URL, pool_pre_ping=True)
    yield eng
    eng.dispose()


@pytest.fixture
def client():
    with TestClient(app) as local:
        yield local


@pytest.fixture
def start(owner):
    """다른 시험의 기록이 없는 하루. 앞 시험의 마지막 기록보다 이틀 뒤다."""
    with owner.connect() as db:
        last = db.scalar(text("SELECT max(recorded_at) FROM report_audit_logs"))
    floor = datetime(2031, 1, 1, tzinfo=UTC)
    return max(last or floor, floor) + timedelta(days=2)


@pytest.fixture
def org(owner):
    """새 기관. 공용 O1에 자료를 쌓으면 O1 전체를 세는 다른 시험이 달라진다."""
    return add_org(owner)


def add_org(owner):
    name = "S" + uuid4().hex[:8]
    with owner.begin() as db:
        db.execute(
            text("INSERT INTO organizations VALUES (:o,:n)"), {"o": name, "n": name}
        )
    for letter, role in (("r", "REQUESTER"), ("p", "APPROVER")):
        _ensure_account(owner, f"{letter}-{name.lower()}", name, role)
    return name


def member(org, letter="r"):
    return f"{letter}-{org.lower()}"


def url(org, path="audit/summary"):
    return f"/api/v1/orgs/{org}/{path}"


def report(owner, org):
    author = member(org) + "@example.test"
    return _seed_draft_report(owner, org=org, author_email=author)["report_id"]


def log(owner, key, version, at, action="EDIT", after="APPROVED"):
    """기록 하나를 남기고 리포트 버전을 맞춘다."""
    with owner.begin() as db:
        db.execute(
            text("""INSERT INTO report_audit_logs (org_id,report_id,version,action,
            after_status,request_id,body_hash,recorded_at)
            SELECT org_id,id,:v,:action,:after,:req,repeat('a',64),:at
            FROM reports WHERE id=:id"""),
            {
                "id": key,
                "v": version,
                "action": action,
                "after": after,
                "req": uuid4(),
                "at": at,
            },
        )
        db.execute(
            text("UPDATE reports SET version=:v WHERE id=:id"),
            {"v": version, "id": key},
        )


def deliver(owner, key, state, attempts=1):
    delivery = uuid4()
    with owner.begin() as db:
        db.execute(
            text("""INSERT INTO deliveries (org_id,id,report_id,requested_by,
            approval_hash,state,accepted_at,provider_ref)
            SELECT org_id,:d,id,author_id,repeat('a',64),CAST(:s AS text),
                   CASE WHEN CAST(:s AS text)='ACCEPTED' THEN now() END,
                   CASE WHEN CAST(:s AS text)='ACCEPTED' THEN 'mock' END
            FROM reports WHERE id=:id"""),
            {"d": delivery, "s": state, "id": key},
        )
        for number in range(1, attempts + 1):
            db.execute(
                text("""INSERT INTO delivery_attempts (org_id,delivery_id,attempt_no,
                started_at,ended_at,outcome)
                SELECT org_id,id,:n,now(),now(),'FAILED' FROM deliveries WHERE id=:d"""),
                {"n": number, "d": delivery},
            )


def summary(client, org, start, *, who=None, days=1, **query):
    params = {
        "from": start.isoformat(),
        "until": (start + timedelta(days=days)).isoformat(),
        **query,
    }
    r = client.get(url(org), headers=auth(client, who or member(org)), params=params)
    assert r.status_code == 200, r.text
    assert_contract(r, "auditSummary")
    assert r.headers["cache-control"] == "no-store"
    return r.json(), params


def test_counts_match_history_and_boundaries(client, owner, org, start):
    other = add_org(owner)
    first, second = report(owner, org), report(owner, org)
    foreign = report(owner, other)
    log(owner, first, 2, start - timedelta(microseconds=1), "REJECT", "REJECTED")
    log(owner, first, 3, start, "REJECT", "REJECTED")
    log(owner, first, 4, start + HOUR, "RETRY")
    log(owner, second, 2, start + HOUR, "ACCEPTED", "SENT")
    log(owner, second, 3, start + 2 * HOUR, "RECONCILE", "SENT")
    log(owner, second, 4, start + timedelta(days=1), "RETRY")
    log(owner, foreign, 2, start + HOUR, "RETRY")
    with unchanged_database():
        total, params = summary(client, org, start)
        assert total == {
            "records": 4,
            "accepted": 2,
            "rejected": 1,
            "retried": 1,
            "exhausted": 0,
            "unresolved": 0,
            "unresolvedReportId": None,
        }
        page = client.get(
            url(org, "audit"), headers=auth(client, member(org, "p")), params=params
        )
        assert len(page.json()["items"]) == total["records"]
        one, _ = summary(client, org, start, reportId=str(first))
        assert (one["records"], one["accepted"], one["rejected"]) == (2, 0, 1)
        none, _ = summary(client, org, start, days=0)
        assert (none["records"], none["unresolvedReportId"]) == (0, None)


def test_unresolved_counts_reports_still_unknown(client, owner, org, start):
    old, new, solved, moved = (report(owner, org) for _ in range(4))
    # 같은 리포트의 앞선 불명 기록은 한 번만 센다.
    log(owner, new, 2, start + HOUR, "UNKNOWN")
    log(owner, new, 3, start + 5 * HOUR, "UNKNOWN")
    log(owner, old, 2, start + 3 * HOUR, "UNKNOWN")
    log(owner, solved, 2, start + HOUR, "UNKNOWN")
    log(owner, solved, 3, start + 2 * HOUR, "RECONCILE", "SENT")
    log(owner, moved, 2, start + HOUR, "UNKNOWN")
    log(owner, moved, 3, start + timedelta(days=1), "UNKNOWN")
    for key, state in (
        (old, "UNKNOWN"),
        (new, "UNKNOWN"),
        (solved, "ACCEPTED"),
        (moved, "UNKNOWN"),
    ):
        deliver(owner, key, state)
    total, _ = summary(client, org, start, who="admin")
    assert (total["records"], total["unresolved"]) == (6, 2)
    assert total["unresolvedReportId"] == str(old)


def test_exhausted_needs_three_attempts_and_failed_now(client, owner, org, start):
    for state, attempts in (("FAILED", 3), ("FAILED", 2), ("UNKNOWN", 3)):
        key = report(owner, org)
        log(owner, key, 2, start + HOUR, "FAILED")
        deliver(owner, key, state, attempts)
    total, _ = summary(client, org, start)
    assert (total["exhausted"], total["unresolved"]) == (1, 1)


def test_refusals_change_nothing(client, owner, org, start):
    other = add_org(owner)
    foreign = report(owner, other)
    until = start + timedelta(days=1)
    good = {"from": start.isoformat(), "until": until.isoformat()}
    late = {"until": (start + timedelta(days=90, seconds=1)).isoformat()}
    headers = auth(client, member(org))
    with unchanged_database():
        for query, status, name, field in (
            ({"reportId": str(foreign)}, 404, "NOT_FOUND", None),
            ({"reportId": str(uuid4())}, 404, "NOT_FOUND", None),
            ({"reportId": "x"}, 422, "INVALID_INPUT", "reportId"),
            (late, 422, "INVALID_INPUT", "until"),
            ({"from": "2031-01-01"}, 422, "INVALID_INPUT", "from"),
        ):
            r = client.get(url(org), headers=headers, params=good | query)
            assert_error(r, status, name, field)
        r = client.get(url(org), headers=headers)
        assert_error(r, 422, "INVALID_INPUT", "from")
        assert_error(client.get(url(org), params=good), 401, "INVALID_TOKEN")
        for hidden in (other, "NO_SUCH_ORG"):
            r = client.get(url(hidden), headers=headers, params=good)
            assert_error(r, 404, "NOT_FOUND")
