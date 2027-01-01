"""C2.1 확정 실패 재시도와 결과 대사 시험 (T1~T3, G1~G3).

실제 PostgreSQL 16과 로컬 모의 수신기(tests/delivery/sinks)로 검증한다.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import json
import threading
from uuid import UUID, uuid4

import pytest
from app import clock
from app.errors import DomainError
from core.ports import Actor, Scope, approval_digest
from fastapi.testclient import TestClient
from main import app
from modules.delivery.worker import run_pending
from sqlalchemy import create_engine, text

from tests.delivery.sinks import MockSink, SinkAdapter, simulate_crash_after_accept
from tests.support.http import assert_contract, assert_error, auth, token

OWNER_URL = "postgresql+psycopg://postgres:local-owner-only@db/edupulse_d0"
WEEK_START = "2025-02-17"


@pytest.fixture(scope="module")
def owner():
    eng = create_engine(OWNER_URL, pool_pre_ping=True)
    yield eng
    eng.dispose()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def fixed_clock(monkeypatch: pytest.MonkeyPatch):
    fc = clock.FixedClock(datetime(2025, 3, 3, 0, 0, tzinfo=UTC))
    monkeypatch.setattr(clock, "CLOCK", fc)
    return fc


def _account_id(owner, email: str) -> UUID:
    with owner.connect() as db:
        val = db.scalar(
            text("SELECT id FROM accounts WHERE email=:email"), {"email": email}
        )
    assert val is not None
    return val


def _seed_batch_id(owner, org: str) -> UUID:
    with owner.connect() as db:
        val = db.scalar(
            text("SELECT id FROM batches WHERE org_id=:org LIMIT 1"), {"org": org}
        )
    assert val is not None
    return val


def _make_recipient(
    owner,
    *,
    org: str = "O1",
    channel: str = "EMAIL",
) -> tuple[UUID, str]:
    rid = uuid4()
    secret = f"secret/{org}/{rid}/target@example.test"
    with owner.begin() as db:
        db.execute(
            text(
                """INSERT INTO recipients
                (org_id, id, user_id, channel, masked_label, secret_ref,
                 version, active, consent_at, revoked_at)
                VALUES (:org, :id, NULL, :channel, :label, :secret,
                        1, true, :consent_at, NULL)"""
            ),
            {
                "org": org,
                "id": rid,
                "channel": channel,
                "label": f"{org.lower()}-ops@***",
                "secret": secret,
                "consent_at": datetime(2025, 3, 2, 15, 0, tzinfo=UTC),
            },
        )
    return rid, secret


def _make_approved_report(
    owner,
    *,
    org: str = "O1",
    recipient_id: UUID,
    channel: str = "EMAIL",
    body: str = "승인된 C2.1 주간 코칭 본문입니다.",
) -> tuple[UUID, str]:
    author_id = _account_id(
        owner, "r1@example.test" if org == "O1" else "r2@example.test"
    )
    approver_id = _account_id(
        owner, "p1@example.test" if org == "O1" else "p2@example.test"
    )
    batch_id = _seed_batch_id(owner, org)
    gen_id = uuid4()
    rep_id = uuid4()
    facts = {
        "batchId": str(batch_id),
        "weekStart": WEEK_START,
        "courseId": None,
        "metrics": {
            "observed": 4,
            "active": 1,
            "activeRate": 25,
            "sessions": 2,
            "meanMinutes": 30,
            "progressPairs": 1,
            "meanProgress": 20,
            "watch": 2,
            "high": 1,
            "stalled": 0,
            "riskTotal": 3,
        },
        "personal": None,
        "metricVersion": "v1",
        "rendererVersion": "v1",
    }
    digest = approval_digest(
        {
            "body": body,
            "facts": facts,
            "channel": channel,
            "recipientId": str(recipient_id),
            "recipientVersion": 1,
            "rendererVersion": "v1",
        }
    )
    now = datetime(2025, 3, 3, 0, 0, tzinfo=UTC)
    with owner.begin() as db:
        db.execute(
            text(
                """INSERT INTO generations
                (org_id, kind, id, batch_id, creator_id, week_start, course_id,
                 recipient_id, recipient_version, facts, metric_version, state, created_at, finished_at)
                VALUES (:org,'ORG_SUMMARY', :gid, :bid, :cid, :ws, NULL, :rid, 1,
                        CAST(:facts AS jsonb), 'v1', 'SUCCEEDED', :now, :now)"""
            ),
            {
                "org": org,
                "gid": gen_id,
                "bid": batch_id,
                "cid": author_id,
                "ws": WEEK_START,
                "rid": recipient_id,
                "facts": json.dumps(facts),
                "now": now,
            },
        )
        db.execute(
            text(
                """INSERT INTO reports
                (org_id, kind, id, generation_id, parent_id, author_id, week_start, course_id,
                 recipient_id, recipient_version, status, version, body,
                 approved_by, approved_at, approval_hash, created_at, updated_at)
                VALUES (:org,'ORG_SUMMARY', :id, :gid, NULL, :aid, :ws, NULL, :rid, 1,
                        'APPROVED', 3, :body, :pby, :now, :ahash, :now, :now)"""
            ),
            {
                "org": org,
                "id": rep_id,
                "gid": gen_id,
                "aid": author_id,
                "ws": WEEK_START,
                "rid": recipient_id,
                "body": body,
                "pby": approver_id,
                "now": now,
                "ahash": digest,
            },
        )
    return rep_id, digest


def _queue_via_http(client: TestClient, user: str, org: str, report_id: UUID) -> UUID:
    res = client.post(
        f"/api/v1/orgs/{org}/reports/{report_id}/send",
        headers=auth(client, user, key=True),
        json={"version": 3},
    )
    assert res.status_code == 202, res.text
    return UUID(res.json()["deliveryId"])


def _snapshot(owner, org: str, report_id: UUID, delivery_id: UUID) -> dict:
    with owner.connect() as db:
        rep = (
            db.execute(
                text(
                    "SELECT status, version, sent_at FROM reports WHERE org_id=:o AND id=:id"
                ),
                {"o": org, "id": report_id},
            )
            .mappings()
            .one()
        )
        dlv = (
            db.execute(
                text(
                    """SELECT state, accepted_at, provider_ref, error_code
                    FROM deliveries WHERE org_id=:o AND id=:id"""
                ),
                {"o": org, "id": delivery_id},
            )
            .mappings()
            .one()
        )
        attempts = (
            db.execute(
                text(
                    """SELECT attempt_no, outcome, error_code, provider_ref
                    FROM delivery_attempts WHERE org_id=:o AND delivery_id=:id
                    ORDER BY attempt_no ASC"""
                ),
                {"o": org, "id": delivery_id},
            )
            .mappings()
            .all()
        )
        audits = (
            db.execute(
                text(
                    """SELECT version, actor_id, action, before_status, after_status, reason
                    FROM report_audit_logs WHERE org_id=:o AND report_id=:id
                    ORDER BY version ASC"""
                ),
                {"o": org, "id": report_id},
            )
            .mappings()
            .all()
        )
    return {
        "report": dict(rep),
        "delivery": dict(dlv),
        "attempts": [dict(a) for a in attempts],
        "audits": [dict(a) for a in audits],
    }


def _make_unknown_delivery(
    client: TestClient,
    owner,
    fixed_clock,
    *,
    org: str = "O1",
    accepted_at_provider: bool = True,
) -> tuple[UUID, UUID, MockSink, str | None]:
    user = "p1" if org == "O1" else "p2"
    rid, secret = _make_recipient(owner, org=org)
    body = "승인된 장애 복구 시연 본문입니다."
    rep_id, digest = _make_approved_report(owner, org=org, recipient_id=rid, body=body)
    delivery_id = _queue_via_http(client, user, org, rep_id)
    sink = MockSink("EMAIL")
    interrupted = simulate_crash_after_accept(
        sink=sink,
        channel="EMAIL",
        target_ref=secret,
        body=body,
        approval_hash=digest,
        claim_at=fixed_clock.now(),
        accepted_at_provider=accepted_at_provider,
    )
    assert interrupted.delivery_id == delivery_id
    assert interrupted.expired_count == 1
    fixed_clock.advance(seconds=61)
    return rep_id, delivery_id, sink, interrupted.provider_ref


def test_t1_unknown_retry_forbidden_missing_evidence_422_approver_reconcile_403(
    client: TestClient, owner, fixed_clock
):
    """C2.1-T1: UNKNOWN 재시도 400, 증빙 누락 422, P 대사 403, 거부 시 DB·감사 변화 0."""
    rep_id, delivery_id, sink, _ = _make_unknown_delivery(
        client, owner, fixed_clock, org="O1", accepted_at_provider=True
    )
    before = _snapshot(owner, "O1", rep_id, delivery_id)
    assert before["delivery"]["state"] == "UNKNOWN"
    assert before["report"]["version"] == 5

    # 1. UNKNOWN 재시도 금지 (400 INVALID_STATE)
    res_retry = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/retry",
        headers=auth(client, "p1", key=True),
        json={"version": 5},
    )
    assert_error(res_retry, 400, "INVALID_STATE")
    assert_contract(res_retry, "retry")

    # 2. 증빙 누락 / 빈 문자열 / 공백 전용 (422 INVALID_INPUT)
    for payload in (
        {"version": 5, "outcome": "ACCEPTED"},
        {"version": 5, "outcome": "ACCEPTED", "evidenceRef": ""},
        {"version": 5, "outcome": "ACCEPTED", "evidenceRef": "   "},
    ):
        res_ev = client.post(
            f"/api/v1/orgs/O1/deliveries/{delivery_id}/reconcile",
            headers=auth(client, "admin", key=True),
            json=payload,
        )
        assert_error(res_ev, 422, "INVALID_INPUT", field="evidenceRef")
        assert_contract(res_ev, "reconcile")

    # 3. P·R 대사 금지 (403 FORBIDDEN)
    for role_user in ("p1", "r1"):
        res_forbid = client.post(
            f"/api/v1/orgs/O1/deliveries/{delivery_id}/reconcile",
            headers=auth(client, role_user, key=True),
            json={
                "version": 5,
                "outcome": "ACCEPTED",
                "evidenceRef": "prov-ref-001",
            },
        )
        assert_error(res_forbid, 403, "FORBIDDEN")
        assert_contract(res_forbid, "reconcile")

    # 4. 타 기관 P 접근 차단 (404 NOT_FOUND)
    res_cross = client.post(
        f"/api/v1/orgs/O2/deliveries/{delivery_id}/retry",
        headers=auth(client, "p2", key=True),
        json={"version": 5},
    )
    assert_error(res_cross, 404, "NOT_FOUND")
    assert_contract(res_cross, "retry")

    # 거부 건 모두 DB·감사·외부 호출 변화 0
    after = _snapshot(owner, "O1", rep_id, delivery_id)
    assert after == before
    assert sink.count == 1


def test_t2_failed_retry_reuses_delivery_id_and_blocks_fourth_attempt(
    client: TestClient, owner, fixed_clock
):
    """C2.1-T2: FAILED 재등록 시 같은 deliveryId 재사용, 3회 실패 후 4차 시도 차단."""
    rid, _ = _make_recipient(owner, org="O1")
    rep_id, _ = _make_approved_report(owner, org="O1", recipient_id=rid)
    delivery_id = _queue_via_http(client, "p1", "O1", rep_id)

    reject_sink = MockSink("EMAIL")
    adapters = {"EMAIL": SinkAdapter(reject_sink, reject_code="PROVIDER_REJECTED")}

    # 1차 시도 실패 (v4 -> v5)
    assert run_pending(adapters=adapters, now=fixed_clock.now()) == 1
    snap1 = _snapshot(owner, "O1", rep_id, delivery_id)
    assert snap1["delivery"]["state"] == "FAILED"
    assert snap1["report"]["version"] == 5
    assert len(snap1["attempts"]) == 1

    # 1차 재등록 (v5 -> v6) + 동일 멱등 키 재생
    retry_headers = auth(client, "p1", key=True)
    r1 = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/retry",
        headers=retry_headers,
        json={"version": 5},
    )
    assert r1.status_code == 202, r1.text
    assert_contract(r1, "retry")
    assert r1.json() == {
        "reportId": str(rep_id),
        "version": 6,
        "status": "APPROVED",
        "deliveryId": str(delivery_id),
    }
    r1_dup = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/retry",
        headers=retry_headers,
        json={"version": 5},
    )
    assert r1_dup.status_code == 202
    assert r1_dup.json() == r1.json()

    # 2차 시도 실패 (v6 -> v7)
    fixed_clock.advance(seconds=5)
    assert run_pending(adapters=adapters, now=fixed_clock.now()) == 1
    snap2 = _snapshot(owner, "O1", rep_id, delivery_id)
    assert snap2["delivery"]["state"] == "FAILED"
    assert snap2["report"]["version"] == 7
    assert [a["attempt_no"] for a in snap2["attempts"]] == [1, 2]

    # 2차 재등록 (v7 -> v8)
    r2 = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/retry",
        headers=auth(client, "p1", key=True),
        json={"version": 7},
    )
    assert r2.status_code == 202, r2.text
    assert_contract(r2, "retry")
    assert r2.json()["deliveryId"] == str(delivery_id)
    assert r2.json()["version"] == 8

    # 3차 시도 실패 (v8 -> v9)
    fixed_clock.advance(seconds=5)
    assert run_pending(adapters=adapters, now=fixed_clock.now()) == 1
    snap3 = _snapshot(owner, "O1", rep_id, delivery_id)
    assert snap3["delivery"]["state"] == "FAILED"
    assert snap3["report"]["version"] == 9
    assert [a["attempt_no"] for a in snap3["attempts"]] == [1, 2, 3]
    assert [a["action"] for a in snap3["audits"]] == [
        "QUEUE",
        "FAILED",
        "RETRY",
        "FAILED",
        "RETRY",
        "FAILED",
    ]

    # 4차 시도 차단 (400 RETRY_EXHAUSTED)
    r4 = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/retry",
        headers=auth(client, "p1", key=True),
        json={"version": 9},
    )
    assert_error(r4, 400, "RETRY_EXHAUSTED")
    assert_contract(r4, "retry")
    assert _snapshot(owner, "O1", rep_id, delivery_id) == snap3


def test_t3_reconcile_race_single_winner_and_retry_only_after_failed_reconcile(
    client: TestClient, owner, fixed_clock
):
    """C2.1-T3: 대사 경합 한 건 성공, 미접수 확인 후에만 재시도 및 기존 UNKNOWN 시도 보존."""
    admin_tok = token(client, "admin")

    # (A) 미접수 대사 경합 -> 한 건만 성공 -> P 재시도 -> 정상 접수
    rep_id, delivery_id, sink, _ = _make_unknown_delivery(
        client, owner, fixed_clock, org="O1", accepted_at_provider=False
    )
    barrier = threading.Barrier(2)

    def _call_reconcile(ev_ref: str) -> tuple[int, dict]:
        with TestClient(app) as local_client:
            barrier.wait(timeout=5)
            resp = local_client.post(
                f"/api/v1/orgs/O1/deliveries/{delivery_id}/reconcile",
                headers={
                    "Authorization": f"Bearer {admin_tok}",
                    "Idempotency-Key": str(uuid4()),
                },
                json={"version": 5, "outcome": "FAILED", "evidenceRef": ev_ref},
            )
            assert_contract(resp, "reconcile")
            return resp.status_code, resp.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_call_reconcile, "provider-miss-001")
        f2 = pool.submit(_call_reconcile, "provider-miss-002")
        results = [f1.result(timeout=10), f2.result(timeout=10)]

    statuses = sorted(code for code, _ in results)
    assert statuses == [200, 409], results
    winner_body = next(body for code, body in results if code == 200)
    loser_body = next(body for code, body in results if code == 409)
    assert winner_body == {
        "reportId": str(rep_id),
        "version": 6,
        "status": "APPROVED",
    }
    assert loser_body["code"] == "VERSION_CONFLICT"

    after_reconcile = _snapshot(owner, "O1", rep_id, delivery_id)
    assert after_reconcile["delivery"]["state"] == "FAILED"
    assert after_reconcile["delivery"]["provider_ref"] is None
    assert after_reconcile["delivery"]["accepted_at"] is None
    assert after_reconcile["report"]["status"] == "APPROVED"
    assert after_reconcile["report"]["version"] == 6
    assert len(after_reconcile["attempts"]) == 1
    assert after_reconcile["attempts"][0]["outcome"] == "UNKNOWN"
    reconcile_audits = [
        a for a in after_reconcile["audits"] if a["action"] == "RECONCILE"
    ]
    assert len(reconcile_audits) == 1
    assert reconcile_audits[0]["reason"] in {"provider-miss-001", "provider-miss-002"}

    # 미접수 확인 후 P 재시도 -> 202 -> 워커 정상 접수
    res_retry = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/retry",
        headers=auth(client, "p1", key=True),
        json={"version": 6},
    )
    assert res_retry.status_code == 202, res_retry.text
    assert_contract(res_retry, "retry")
    assert res_retry.json()["deliveryId"] == str(delivery_id)
    assert res_retry.json()["version"] == 7

    fixed_clock.advance(seconds=5)
    assert (
        run_pending(adapters={"EMAIL": SinkAdapter(sink)}, now=fixed_clock.now()) == 1
    )
    final_snap = _snapshot(owner, "O1", rep_id, delivery_id)
    assert final_snap["delivery"]["state"] == "ACCEPTED"
    assert final_snap["report"]["status"] == "SENT"
    assert final_snap["report"]["version"] == 8
    assert [(a["attempt_no"], a["outcome"]) for a in final_snap["attempts"]] == [
        (1, "UNKNOWN"),
        (2, "ACCEPTED"),
    ]

    # (B) 접수(ACCEPTED) 대사 -> SENT 전이, 기존 UNKNOWN 시도 보존, 이후 재시도 불가
    rep2, dlv2, _, prov_ref = _make_unknown_delivery(
        client, owner, fixed_clock, org="O1", accepted_at_provider=True
    )
    assert prov_ref is not None
    res_acc = client.post(
        f"/api/v1/orgs/O1/deliveries/{dlv2}/reconcile",
        headers=auth(client, "admin", key=True),
        json={"version": 5, "outcome": "ACCEPTED", "evidenceRef": prov_ref},
    )
    assert res_acc.status_code == 200, res_acc.text
    assert_contract(res_acc, "reconcile")
    assert res_acc.json() == {"reportId": str(rep2), "version": 6, "status": "SENT"}
    snap2 = _snapshot(owner, "O1", rep2, dlv2)
    assert snap2["delivery"]["state"] == "ACCEPTED"
    assert snap2["delivery"]["provider_ref"] == prov_ref
    assert snap2["delivery"]["accepted_at"] is not None
    assert snap2["report"]["status"] == "SENT"
    assert snap2["report"]["sent_at"] is not None
    assert snap2["attempts"][0]["outcome"] == "UNKNOWN"

    res_retry_sent = client.post(
        f"/api/v1/orgs/O1/deliveries/{dlv2}/retry",
        headers=auth(client, "p1", key=True),
        json={"version": 6},
    )
    assert_error(res_retry_sent, 400, "INVALID_STATE")


def test_g1_retry_returns_400_after_three_failed_attempts(
    client: TestClient, owner, fixed_clock
):
    """C2.1-G1: 실패 3회 소진 뒤 재시도는 400(RETRY_EXHAUSTED)이다."""
    rid, _ = _make_recipient(owner, org="O1")
    rep_id, _ = _make_approved_report(owner, org="O1", recipient_id=rid)
    delivery_id = _queue_via_http(client, "p1", "O1", rep_id)

    now = fixed_clock.now()
    with owner.begin() as db:
        db.execute(
            text(
                """UPDATE deliveries SET state='FAILED', lease_until=NULL,
                error_code='PROVIDER_REJECTED' WHERE org_id='O1' AND id=:id"""
            ),
            {"id": delivery_id},
        )
        for attempt_no in (1, 2, 3):
            db.execute(
                text(
                    """INSERT INTO delivery_attempts
                    (org_id, delivery_id, attempt_no, started_at, ended_at, outcome, error_code)
                    VALUES ('O1', :id, :no, :t1, :t2, 'FAILED', 'PROVIDER_REJECTED')"""
                ),
                {
                    "id": delivery_id,
                    "no": attempt_no,
                    "t1": now + timedelta(seconds=attempt_no * 2),
                    "t2": now + timedelta(seconds=attempt_no * 2 + 1),
                },
            )

    before = _snapshot(owner, "O1", rep_id, delivery_id)
    res = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/retry",
        headers=auth(client, "p1", key=True),
        json={"version": before["report"]["version"]},
    )
    assert_error(res, 400, "RETRY_EXHAUSTED")
    assert_contract(res, "retry")
    assert _snapshot(owner, "O1", rep_id, delivery_id) == before


def test_g2_concurrent_reconcile_records_single_audit(
    client: TestClient, owner, fixed_clock
):
    """C2.1-G2: 대사 화면 두 개가 경합해도 감사 추가는 한 건이다."""
    admin_tok = token(client, "admin")
    rep_id, delivery_id, _, prov_ref = _make_unknown_delivery(
        client, owner, fixed_clock, org="O1", accepted_at_provider=True
    )
    assert prov_ref is not None
    before = _snapshot(owner, "O1", rep_id, delivery_id)
    barrier = threading.Barrier(2)

    def _run(outcome: str, ref: str) -> tuple[int, dict]:
        with TestClient(app) as local_client:
            barrier.wait(timeout=5)
            resp = local_client.post(
                f"/api/v1/orgs/O1/deliveries/{delivery_id}/reconcile",
                headers={
                    "Authorization": f"Bearer {admin_tok}",
                    "Idempotency-Key": str(uuid4()),
                },
                json={"version": 5, "outcome": outcome, "evidenceRef": ref},
            )
            assert_contract(resp, "reconcile")
            return resp.status_code, resp.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_run, "ACCEPTED", prov_ref)
        f2 = pool.submit(_run, "FAILED", "provider-miss-race")
        out = [f1.result(timeout=10), f2.result(timeout=10)]

    assert sorted(code for code, _ in out) == [200, 409], out
    after = _snapshot(owner, "O1", rep_id, delivery_id)
    assert after["report"]["version"] == before["report"]["version"] + 1
    assert len(after["audits"]) == len(before["audits"]) + 1
    new_audit = after["audits"][-1]
    assert new_audit["action"] == "RECONCILE"
    assert after["attempts"] == before["attempts"]
    if after["delivery"]["state"] == "ACCEPTED":
        assert after["report"]["status"] == "SENT"
        assert after["delivery"]["provider_ref"] == prov_ref
        assert after["report"]["sent_at"] is not None
    else:
        assert after["delivery"]["state"] == "FAILED"
        assert after["report"]["status"] == "APPROVED"
        assert after["delivery"]["provider_ref"] is None
        assert after["report"]["sent_at"] is None


def test_g3_unknown_without_evidence_never_becomes_accepted(
    client: TestClient, owner, fixed_clock
):
    """C2.1-G3: UNKNOWN에 증빙이 없으면 접수로 바꾸지 않는다."""
    from modules.delivery.recovery import reconcile

    admin_id = _account_id(owner, "admin@example.test")
    rep_id, delivery_id, _, _ = _make_unknown_delivery(
        client, owner, fixed_clock, org="O1", accepted_at_provider=True
    )
    before = _snapshot(owner, "O1", rep_id, delivery_id)

    for bad_body in (
        {"version": 5, "outcome": "ACCEPTED"},
        {"version": 5, "outcome": "ACCEPTED", "evidenceRef": None},
        {"version": 5, "outcome": "ACCEPTED", "evidenceRef": ""},
        {"version": 5, "outcome": "ACCEPTED", "evidenceRef": " \t\n "},
    ):
        res = client.post(
            f"/api/v1/orgs/O1/deliveries/{delivery_id}/reconcile",
            headers=auth(client, "admin", key=True),
            json=bad_body,
        )
        assert_error(res, 422, "INVALID_INPUT", field="evidenceRef")
        assert_contract(res, "reconcile")

    scope = Scope(Actor(admin_id, None, "ADMIN"), "O1", uuid4())
    with pytest.raises(DomainError) as exc_info:
        reconcile(scope, delivery_id, 5, "ACCEPTED", "   ")
    assert exc_info.value.status == 422
    assert exc_info.value.code == "INVALID_INPUT"

    after = _snapshot(owner, "O1", rep_id, delivery_id)
    assert after == before
    assert after["delivery"]["state"] == "UNKNOWN"
    assert after["delivery"]["provider_ref"] is None
    assert after["delivery"]["accepted_at"] is None
    assert after["report"]["status"] == "APPROVED"
    assert after["report"]["sent_at"] is None
