"""관문 시험: 비활성 기관의 발송 건은 외부 호출 없이 차단되어야 한다."""

from datetime import UTC, datetime

import pytest
from app import clock
from fastapi.testclient import TestClient
from main import app
from sqlalchemy import create_engine, text

from tests.delivery.sinks import MockSink, SinkAdapter
from tests.steps.c1_2.test_c1_2 import (
    OWNER_URL,
    _delivery_row,
    _make_approved_report,
    _make_recipient,
    _queue_via_api,
    _report_row,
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


def test_gate_inactive_org_blocked_before_external_send(
    owner, client: TestClient, fixed_clock
):
    """큐 등록 후 기관이 비활성화되면 외부 발송을 차단해야 한다(05_ERD 비활성 기관 업무 처리 금지)."""
    from modules.delivery.worker import run_pending

    rid, _ = _make_recipient(
        owner, org="O2", channel="EMAIL", masked_label="gate-org@***"
    )
    _, rep_id, _ = _make_approved_report(
        owner, org="O2", recipient_id=rid, channel="EMAIL"
    )
    delivery_id, _ = _queue_via_api(client, rep_id, org="O2", actor="p2")

    sink = MockSink("EMAIL")
    adapters = {
        "EMAIL": SinkAdapter(sink),
        "SLACK": SinkAdapter(MockSink("SLACK")),
    }
    try:
        with owner.begin() as db:
            db.execute(text("UPDATE organizations SET active=false WHERE id='O2'"))
        run_pending(fixed_clock.now(), adapters=adapters)
    finally:
        with owner.begin() as db:
            db.execute(text("UPDATE organizations SET active=true WHERE id='O2'"))

    assert sink.count == 0
    assert _delivery_row(owner, "O2", delivery_id)["state"] != "ACCEPTED"
    assert _report_row(owner, "O2", rep_id)["status"] == "APPROVED"
