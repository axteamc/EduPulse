"""관문 시험: 재시도(attempt 2) 진행 중 지연된 이전 시도(attempt 1)의 중복 외부 발송 차단."""

from datetime import UTC, datetime

import pytest
from app import clock
from fastapi.testclient import TestClient
from main import app
from sqlalchemy import create_engine, text

from tests.delivery.sinks import MockSink, SinkAdapter
from tests.steps.c1_2.test_c1_2 import (
    OWNER_URL,
    _make_approved_report,
    _make_recipient,
    _queue_via_api,
)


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


def test_gate_stale_attempt_must_not_send_during_retry(
    owner, client: TestClient, fixed_clock
):
    """만료된 1차 시도가 2차 시도(재시도 SENDING) 중에 깨어나도 외부 발송을 해서는 안 된다."""
    from modules.delivery.worker import claim, dispatch, expire_leases

    rid, _ = _make_recipient(owner, channel="EMAIL", masked_label="gate-stale@***")
    _, rep_id, _ = _make_approved_report(owner, recipient_id=rid, channel="EMAIL")
    delivery_id, _ = _queue_via_api(client, rep_id)

    # 1) 워커 1이 1차 시도 선점 후 dispatch 직전 지연
    attempt1 = claim(fixed_clock.now())
    assert attempt1 is not None
    assert attempt1.delivery_id == delivery_id
    assert attempt1.attempt_no == 1

    # 2) 61초 경과 → 임대 만료 복구(UNKNOWN)
    fixed_clock.advance(seconds=61)
    assert expire_leases(fixed_clock.now()) == 1

    # 3) 관리자 대사(FAILED) 후 승인자 재시도(QUEUED) 시뮬레이션
    with owner.begin() as db:
        db.execute(
            text(
                "UPDATE deliveries SET state='QUEUED', lease_until=NULL, error_code=NULL "
                "WHERE org_id='O1' AND id=:id"
            ),
            {"id": delivery_id},
        )

    # 4) 워커 2가 2차 시도 선점 (deliveries.state='SENDING', lease_until=새 임대)
    attempt2 = claim(fixed_clock.now())
    assert attempt2 is not None
    assert attempt2.delivery_id == delivery_id
    assert attempt2.attempt_no == 2

    # 5) 지연됐던 워커 1이 깨어나 이미 만료된 attempt1을 dispatch
    sink = MockSink("EMAIL")
    adapters = {
        "EMAIL": SinkAdapter(sink),
        "SLACK": SinkAdapter(MockSink("SLACK")),
    }
    stale_outcome = dispatch(attempt1, adapters=adapters, now=fixed_clock.now())

    # 1차 시도는 이미 종료됐으므로 외부 호출 0회, applied=False여야 한다
    assert stale_outcome.applied is False
    assert sink.count == 0

    # 6) 정상적인 2차 시도만 정확히 1회 외부 접수되어야 한다
    fresh_outcome = dispatch(attempt2, adapters=adapters, now=fixed_clock.now())
    assert fresh_outcome.applied is True
    assert fresh_outcome.state == "ACCEPTED"
    assert sink.count == 1
