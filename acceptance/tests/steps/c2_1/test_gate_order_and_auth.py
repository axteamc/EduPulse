"""C2.1 관문 시험: 인증·기관·역할·멱등 키 재생·버전·상태 검사 순서와 입력 경계."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from app import clock
from fastapi.testclient import TestClient
from main import app
from modules.delivery.worker import run_pending
from sqlalchemy import create_engine

from tests.delivery.sinks import MockSink, SinkAdapter
from tests.steps.c2_1.test_c2_1 import (
    OWNER_URL,
    _make_approved_report,
    _make_recipient,
    _make_unknown_delivery,
    _queue_via_http,
    _snapshot,
)
from tests.support.http import assert_contract, assert_error, auth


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


def test_gate_auth_org_role_and_cross_org_isolation(
    client: TestClient, owner, fixed_clock
):
    """미인증 401, retry의 R/M 403, 전역 M의 타 기관 deliveryId 404 및 비활성 기관 404."""
    rep_id, delivery_id, _, _ = _make_unknown_delivery(
        client, owner, fixed_clock, org="O1", accepted_at_provider=True
    )
    before = _snapshot(owner, "O1", rep_id, delivery_id)

    # 1. 미인증 401 (유효 본문 + 유효 Idempotency-Key)
    res_unauth_retry = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/retry",
        headers={"Idempotency-Key": str(uuid4())},
        json={"version": 5},
    )
    assert_error(res_unauth_retry, 401, "INVALID_TOKEN")
    assert_contract(res_unauth_retry, "retry")

    res_unauth_rec = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/reconcile",
        headers={"Idempotency-Key": str(uuid4())},
        json={"version": 5, "outcome": "ACCEPTED", "evidenceRef": "ev-001"},
    )
    assert_error(res_unauth_rec, 401, "INVALID_TOKEN")
    assert_contract(res_unauth_rec, "reconcile")

    # 2. retry는 APPROVER 전용: REQUESTER·ADMIN 모두 403 FORBIDDEN
    for user in ("r1", "admin"):
        res = client.post(
            f"/api/v1/orgs/O1/deliveries/{delivery_id}/retry",
            headers=auth(client, user, key=True),
            json={"version": 5},
        )
        assert_error(res, 403, "FORBIDDEN")
        assert_contract(res, "retry")

    # 3. 전역 ADMIN이 O2 경로에 O1 deliveryId를 넣으면 404 NOT_FOUND (기관 격리)
    res_cross_admin = client.post(
        f"/api/v1/orgs/O2/deliveries/{delivery_id}/reconcile",
        headers=auth(client, "admin", key=True),
        json={"version": 5, "outcome": "ACCEPTED", "evidenceRef": "ev-001"},
    )
    assert_error(res_cross_admin, 404, "NOT_FOUND")
    assert_contract(res_cross_admin, "reconcile")

    # 4. 없는 기관 경로에 ADMIN 요청 시 404 NOT_FOUND
    res_no_org = client.post(
        f"/api/v1/orgs/NO_SUCH_ORG/deliveries/{delivery_id}/reconcile",
        headers=auth(client, "admin", key=True),
        json={"version": 5, "outcome": "ACCEPTED", "evidenceRef": "ev-001"},
    )
    assert_error(res_no_org, 404, "NOT_FOUND")
    assert_contract(res_no_org, "reconcile")

    assert _snapshot(owner, "O1", rep_id, delivery_id) == before


def test_gate_version_checked_before_state_and_idempotency_replay_before_version(
    client: TestClient, owner, fixed_clock
):
    """검사 순서: 키 재생 -> 버전(409) -> 상태(400), 그리고 KEY_REUSED(409)."""
    rep_id, delivery_id, _, prov_ref = _make_unknown_delivery(
        client, owner, fixed_clock, org="O1", accepted_at_provider=True
    )
    assert prov_ref is not None
    before = _snapshot(owner, "O1", rep_id, delivery_id)

    # UNKNOWN 건에 오래된 버전(4)으로 retry: 상태(400)보다 버전(409)이 먼저
    res_stale_retry = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/retry",
        headers=auth(client, "p1", key=True),
        json={"version": 4},
    )
    assert_error(res_stale_retry, 409, "VERSION_CONFLICT")
    assert_contract(res_stale_retry, "retry")
    assert _snapshot(owner, "O1", rep_id, delivery_id) == before

    # reconcile 정상 실행 + 동일 멱등 키 재생(상태 ACCEPTED·버전 6이지만 키 재생이 먼저라 200)
    rec_headers = auth(client, "admin", key=True)
    rec_body = {"version": 5, "outcome": "ACCEPTED", "evidenceRef": prov_ref}
    r1 = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/reconcile",
        headers=rec_headers,
        json=rec_body,
    )
    assert r1.status_code == 200, r1.text
    assert_contract(r1, "reconcile")

    r1_replay = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/reconcile",
        headers=rec_headers,
        json=rec_body,
    )
    assert r1_replay.status_code == 200, r1_replay.text
    assert r1_replay.json() == r1.json()

    # 같은 키로 다른 evidenceRef -> 409 KEY_REUSED
    r1_reuse = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/reconcile",
        headers=rec_headers,
        json={"version": 5, "outcome": "ACCEPTED", "evidenceRef": "other-ref"},
    )
    assert_error(r1_reuse, 409, "KEY_REUSED")
    assert_contract(r1_reuse, "reconcile")

    # ACCEPTED 건에 새 키·오래된 버전(5)으로 reconcile: 상태(400)보다 버전(409)이 먼저
    r_stale_rec = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/reconcile",
        headers=auth(client, "admin", key=True),
        json={"version": 5, "outcome": "FAILED", "evidenceRef": "miss-ref"},
    )
    assert_error(r_stale_rec, 409, "VERSION_CONFLICT")
    assert_contract(r_stale_rec, "reconcile")


def test_gate_input_validation_and_retry_key_reused(
    client: TestClient, owner, fixed_clock
):
    """추가 필드·길이 초과·잘못된 outcome 422와 retry KEY_REUSED 409."""
    rid, _ = _make_recipient(owner, org="O1")
    rep_id, _ = _make_approved_report(owner, org="O1", recipient_id=rid)
    delivery_id = _queue_via_http(client, "p1", "O1", rep_id)

    reject_sink = MockSink("EMAIL")
    assert (
        run_pending(
            adapters={
                "EMAIL": SinkAdapter(reject_sink, reject_code="PROVIDER_REJECTED")
            },
            now=fixed_clock.now(),
        )
        == 1
    )

    # extra field / evidenceRef > 128 / invalid outcome -> 422 INVALID_INPUT
    for bad_payload, expected_field in (
        (
            {"version": 5, "outcome": "ACCEPTED", "evidenceRef": "x" * 129},
            "evidenceRef",
        ),
        ({"version": 5, "outcome": "UNKNOWN", "evidenceRef": "ev-1"}, "outcome"),
        (
            {"version": 5, "outcome": "ACCEPTED", "evidenceRef": "ev-1", "extra": 1},
            "extra",
        ),
    ):
        res = client.post(
            f"/api/v1/orgs/O1/deliveries/{delivery_id}/reconcile",
            headers=auth(client, "admin", key=True),
            json=bad_payload,
        )
        assert_error(res, 422, "INVALID_INPUT", field=expected_field)
        assert_contract(res, "reconcile")

    # retry 성공 후 같은 키에 다른 version -> 409 KEY_REUSED
    retry_headers = auth(client, "p1", key=True)
    ok = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/retry",
        headers=retry_headers,
        json={"version": 5},
    )
    assert ok.status_code == 202, ok.text

    reused = client.post(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}/retry",
        headers=retry_headers,
        json={"version": 6},
    )
    assert_error(reused, 409, "KEY_REUSED")
    assert_contract(reused, "retry")

    # 큐 잔여 정리(다음 시험과 격리)
    assert (
        run_pending(
            adapters={"EMAIL": SinkAdapter(MockSink("EMAIL"))},
            now=fixed_clock.now(),
        )
        == 1
    )
