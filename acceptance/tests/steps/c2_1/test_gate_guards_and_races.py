"""C2.1 관문 시험: 상태 가드·수신처 변경/철회·승인 지문 불일치·재시도 경합·늦은 워커 결과 차단."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
import threading
from uuid import uuid4

import pytest
from app import clock
from fastapi.testclient import TestClient
from main import app
from modules.delivery.worker import claim, dispatch, run_pending
from sqlalchemy import create_engine, text

from tests.delivery.sinks import MockSink, SinkAdapter
from tests.steps.c2_1.test_c2_1 import (
    OWNER_URL,
    _make_approved_report,
    _make_recipient,
    _queue_via_http,
    _snapshot,
)
from tests.support.http import assert_contract, assert_error, auth, token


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


def test_gate_state_guards_for_queued_sending_failed(
    client: TestClient, owner, fixed_clock
):
    """QUEUED·SENDING·FAILED 상태별 retry/reconcile 거절과 DB 불변."""
    rid, _ = _make_recipient(owner, org="O1")
    rep_id, _ = _make_approved_report(owner, org="O1", recipient_id=rid)
    delivery_id = _queue_via_http(client, "p1", "O1", rep_id)

    # 1. QUEUED 상태: retry 400, reconcile 400
    snap_q = _snapshot(owner, "O1", rep_id, delivery_id)
    assert snap_q["delivery"]["state"] == "QUEUED"
    res_q_retry = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/retry",
        headers=auth(client, "p1", key=True),
        json={"version": 4},
    )
    assert_error(res_q_retry, 400, "INVALID_STATE")
    res_q_rec = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/reconcile",
        headers=auth(client, "admin", key=True),
        json={"version": 4, "outcome": "ACCEPTED", "evidenceRef": "ev-q"},
    )
    assert_error(res_q_rec, 400, "INVALID_STATE")
    assert _snapshot(owner, "O1", rep_id, delivery_id) == snap_q

    # 2. SENDING 상태: retry 400, reconcile 400
    attempt = claim(now=fixed_clock.now())
    assert attempt is not None and attempt.delivery_id == delivery_id
    snap_s = _snapshot(owner, "O1", rep_id, delivery_id)
    assert snap_s["delivery"]["state"] == "SENDING"
    res_s_retry = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/retry",
        headers=auth(client, "p1", key=True),
        json={"version": 4},
    )
    assert_error(res_s_retry, 400, "INVALID_STATE")
    res_s_rec = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/reconcile",
        headers=auth(client, "admin", key=True),
        json={"version": 4, "outcome": "FAILED", "evidenceRef": "ev-s"},
    )
    assert_error(res_s_rec, 400, "INVALID_STATE")
    assert _snapshot(owner, "O1", rep_id, delivery_id) == snap_s

    # 3. FAILED 상태: reconcile 400
    reject_sink = MockSink("EMAIL")
    out = dispatch(
        attempt,
        adapters={"EMAIL": SinkAdapter(reject_sink, reject_code="PROVIDER_REJECTED")},
        now=fixed_clock.now(),
    )
    assert out.applied and out.state == "FAILED"
    snap_f = _snapshot(owner, "O1", rep_id, delivery_id)
    res_f_rec = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/reconcile",
        headers=auth(client, "admin", key=True),
        json={"version": 5, "outcome": "ACCEPTED", "evidenceRef": "ev-f"},
    )
    assert_error(res_f_rec, 400, "INVALID_STATE")
    assert _snapshot(owner, "O1", rep_id, delivery_id) == snap_f


def test_gate_retry_blocks_revoked_or_changed_recipient(
    client: TestClient, owner, fixed_clock
):
    """FAILED 재시도 시 수신처 철회(400)와 버전 변경(409) 차단 및 DB 불변."""
    # (A) 수신처 철회 -> 400 RECIPIENT_UNAVAILABLE
    rid1, _ = _make_recipient(owner, org="O1")
    rep1, _ = _make_approved_report(owner, org="O1", recipient_id=rid1)
    dlv1 = _queue_via_http(client, "p1", "O1", rep1)
    assert (
        run_pending(
            adapters={"EMAIL": SinkAdapter(MockSink("EMAIL"), reject_code="ERR")},
            now=fixed_clock.now(),
        )
        == 1
    )
    with owner.begin() as db:
        db.execute(
            text("UPDATE recipients SET revoked_at=:t WHERE org_id='O1' AND id=:id"),
            {"t": fixed_clock.now(), "id": rid1},
        )
    before1 = _snapshot(owner, "O1", rep1, dlv1)
    r1 = client.post(
        f"/api/v1/orgs/O1/deliveries/{dlv1}/retry",
        headers=auth(client, "p1", key=True),
        json={"version": 5},
    )
    assert_error(r1, 400, "RECIPIENT_UNAVAILABLE")
    assert _snapshot(owner, "O1", rep1, dlv1) == before1

    # (B) 수신처 버전 변경 -> 409 RECIPIENT_CHANGED
    rid2, _ = _make_recipient(owner, org="O1")
    rep2, _ = _make_approved_report(owner, org="O1", recipient_id=rid2)
    dlv2 = _queue_via_http(client, "p1", "O1", rep2)
    assert (
        run_pending(
            adapters={"EMAIL": SinkAdapter(MockSink("EMAIL"), reject_code="ERR")},
            now=fixed_clock.now(),
        )
        == 1
    )
    with owner.begin() as db:
        db.execute(
            text(
                "UPDATE recipients SET version=version+1 WHERE org_id='O1' AND id=:id"
            ),
            {"id": rid2},
        )
    before2 = _snapshot(owner, "O1", rep2, dlv2)
    r2 = client.post(
        f"/api/v1/orgs/O1/deliveries/{dlv2}/retry",
        headers=auth(client, "p1", key=True),
        json={"version": 5},
    )
    assert_error(r2, 409, "RECIPIENT_CHANGED")
    assert _snapshot(owner, "O1", rep2, dlv2) == before2


def test_gate_concurrent_retry_race_single_winner(
    client: TestClient, owner, fixed_clock
):
    """FAILED 건에 두 P 요청이 같은 버전·다른 키로 동시 retry하면 정확히 1건만 202."""
    p1_tok = token(client, "p1")
    rid, _ = _make_recipient(owner, org="O1")
    rep_id, _ = _make_approved_report(owner, org="O1", recipient_id=rid)
    delivery_id = _queue_via_http(client, "p1", "O1", rep_id)
    assert (
        run_pending(
            adapters={"EMAIL": SinkAdapter(MockSink("EMAIL"), reject_code="ERR")},
            now=fixed_clock.now(),
        )
        == 1
    )
    before = _snapshot(owner, "O1", rep_id, delivery_id)
    barrier = threading.Barrier(2)

    def _call() -> tuple[int, dict]:
        with TestClient(app) as local_client:
            barrier.wait(timeout=5)
            resp = local_client.post(
                f"/api/v1/orgs/O1/deliveries/{delivery_id}/retry",
                headers={
                    "Authorization": f"Bearer {p1_tok}",
                    "Idempotency-Key": str(uuid4()),
                },
                json={"version": 5},
            )
            assert_contract(resp, "retry")
            return resp.status_code, resp.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_call)
        f2 = pool.submit(_call)
        res = [f1.result(timeout=10), f2.result(timeout=10)]

    assert sorted(code for code, _ in res) == [202, 409], res
    after = _snapshot(owner, "O1", rep_id, delivery_id)
    assert after["delivery"]["state"] == "QUEUED"
    assert after["report"]["version"] == before["report"]["version"] + 1
    assert len(after["audits"]) == len(before["audits"]) + 1
    assert after["audits"][-1]["action"] == "RETRY"

    # 큐 잔여 정리(다음 시험과 격리)
    assert (
        run_pending(
            adapters={"EMAIL": SinkAdapter(MockSink("EMAIL"))},
            now=fixed_clock.now(),
        )
        == 1
    )


def test_gate_get_delivery_contract_and_late_worker_after_reconcile_retry(
    client: TestClient, owner, fixed_clock
):
    """reconcile(FAILED) -> GET delivery -> retry -> 늦은 attempt1 무시 -> GET delivery 계약 확인."""
    rid, _ = _make_recipient(owner, org="O1")
    rep_id, _ = _make_approved_report(owner, org="O1", recipient_id=rid)
    delivery_id = _queue_via_http(client, "p1", "O1", rep_id)

    attempt1 = claim(now=fixed_clock.now())
    assert attempt1 is not None
    fixed_clock.advance(seconds=61)
    assert (
        run_pending(
            adapters={"EMAIL": SinkAdapter(MockSink("EMAIL"))}, now=fixed_clock.now()
        )
        == 0
    )

    r_fail = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/reconcile",
        headers=auth(client, "admin", key=True),
        json={"version": 5, "outcome": "FAILED", "evidenceRef": "miss-001"},
    )
    assert r_fail.status_code == 200, r_fail.text

    g1 = client.get(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}",
        headers=auth(client, "p1"),
    )
    assert g1.status_code == 200
    assert_contract(g1, "delivery")
    assert g1.json()["state"] == "FAILED"
    assert g1.json()["providerRef"] is None
    assert g1.json()["errorCode"] == "RECONCILED_FAILED"
    assert len(g1.json()["attempts"]) == 1
    assert g1.json()["attempts"][0]["outcome"] == "UNKNOWN"

    r_retry = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/retry",
        headers=auth(client, "p1", key=True),
        json={"version": 6},
    )
    assert r_retry.status_code == 202, r_retry.text

    # attempt1의 늦은 결과가 도착해도 무시되어야 함
    late = dispatch(
        attempt1,
        adapters={"EMAIL": SinkAdapter(MockSink("EMAIL"))},
        now=fixed_clock.now(),
    )
    assert late.applied is False

    g2 = client.get(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}",
        headers=auth(client, "p1"),
    )
    assert g2.status_code == 200
    assert_contract(g2, "delivery")
    assert g2.json()["state"] == "QUEUED"
    assert g2.json()["errorCode"] is None

    # 큐 잔여 정리(다음 시험과 격리)
    assert (
        run_pending(
            adapters={"EMAIL": SinkAdapter(MockSink("EMAIL"))},
            now=fixed_clock.now(),
        )
        == 1
    )


def test_gate_retry_rejects_delivery_approval_hash_mismatch(
    client: TestClient, owner, fixed_clock
):
    """deliveries.approval_hash가 reports.approval_hash와 불일치하면 retry가 400 INVALID_STATE로 차단해야 함."""
    rid, _ = _make_recipient(owner, org="O1")
    rep_id, _ = _make_approved_report(owner, org="O1", recipient_id=rid)
    dlv_id = _queue_via_http(client, "p1", "O1", rep_id)
    assert (
        run_pending(
            adapters={"EMAIL": SinkAdapter(MockSink("EMAIL"), reject_code="ERR")},
            now=fixed_clock.now(),
        )
        == 1
    )
    with owner.begin() as db:
        db.execute(
            text(
                "UPDATE deliveries SET approval_hash=:bad WHERE org_id='O1' AND id=:id"
            ),
            {"bad": "0" * 64, "id": dlv_id},
        )
    before = _snapshot(owner, "O1", rep_id, dlv_id)
    try:
        res = client.post(
            f"/api/v1/orgs/O1/deliveries/{dlv_id}/retry",
            headers=auth(client, "p1", key=True),
            json={"version": 5},
        )
        assert_error(res, 400, "INVALID_STATE")
        assert _snapshot(owner, "O1", rep_id, dlv_id) == before
    finally:
        # 결함으로 인해 QUEUED로 바뀐 경우 다른 시험에 영향 없도록 원복
        with owner.begin() as db:
            db.execute(
                text(
                    "UPDATE deliveries SET state='FAILED' WHERE org_id='O1' AND id=:id AND state='QUEUED'"
                ),
                {"id": dlv_id},
            )
