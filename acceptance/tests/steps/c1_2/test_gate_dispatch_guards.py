"""관문 시험: 누락된 전송 전 차단(렌더러 버전 누락·수신처 버전 변경)과 어댑터 장애 분류."""

from datetime import UTC, datetime
import json
import logging

import pytest
from app import clock
from fastapi.testclient import TestClient
from main import app
from sqlalchemy import create_engine, text

from tests.delivery.sinks import MockSink, SinkAdapter
from tests.steps.c1_2.test_c1_2 import (
    OWNER_URL,
    _audit_rows,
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


def test_gate_missing_renderer_version_blocks_without_external_call(
    owner, client: TestClient, fixed_clock
):
    """승인 뒤 facts.rendererVersion이 누락되면 외부 호출 0회, FAILED(APPROVAL_MISMATCH)로 차단한다."""
    from modules.delivery.worker import claim, dispatch

    rid, _ = _make_recipient(owner, channel="EMAIL", masked_label="gate-ren@***")
    gen_id, rep_id, _ = _make_approved_report(owner, recipient_id=rid, channel="EMAIL")
    delivery_id, _ = _queue_via_api(client, rep_id)

    with owner.begin() as db:
        facts = db.scalar(
            text("SELECT facts FROM generations WHERE org_id='O1' AND id=:id"),
            {"id": gen_id},
        )
        assert isinstance(facts, dict)
        facts.pop("rendererVersion", None)
        db.execute(
            text(
                "UPDATE generations SET facts=CAST(:facts AS jsonb) "
                "WHERE org_id='O1' AND id=:id"
            ),
            {"facts": json.dumps(facts), "id": gen_id},
        )

    sink = MockSink("EMAIL")
    adapters = {"EMAIL": SinkAdapter(sink), "SLACK": SinkAdapter(MockSink("SLACK"))}
    attempt = claim(fixed_clock.now())
    assert attempt is not None and attempt.delivery_id == delivery_id
    out = dispatch(attempt, adapters=adapters, now=fixed_clock.now())

    assert out.applied is True
    assert out.state == "FAILED"
    assert out.error_code == "APPROVAL_MISMATCH"
    assert sink.count == 0
    assert _delivery_row(owner, "O1", delivery_id)["state"] == "FAILED"
    assert _report_row(owner, "O1", rep_id)["status"] == "APPROVED"
    assert [a["action"] for a in _audit_rows(owner, "O1", rep_id)] == [
        "QUEUE",
        "FAILED",
    ]


def test_gate_recipient_version_changed_blocks_without_external_call(
    owner, client: TestClient, fixed_clock
):
    """큐 등록 후 수신처 버전이 변경되면 외부 호출 0회, FAILED(RECIPIENT_CHANGED)로 차단한다."""
    from modules.delivery.worker import claim, dispatch

    rid, _ = _make_recipient(owner, channel="EMAIL", masked_label="gate-ver@***")
    _, rep_id, _ = _make_approved_report(owner, recipient_id=rid, channel="EMAIL")
    delivery_id, _ = _queue_via_api(client, rep_id)

    with owner.begin() as db:
        db.execute(
            text(
                "UPDATE recipients SET version=version+1 WHERE org_id='O1' AND id=:id"
            ),
            {"id": rid},
        )

    sink = MockSink("EMAIL")
    adapters = {"EMAIL": SinkAdapter(sink), "SLACK": SinkAdapter(MockSink("SLACK"))}
    attempt = claim(fixed_clock.now())
    assert attempt is not None and attempt.delivery_id == delivery_id
    out = dispatch(attempt, adapters=adapters, now=fixed_clock.now())

    assert out.applied is True
    assert out.state == "FAILED"
    assert out.error_code == "RECIPIENT_CHANGED"
    assert sink.count == 0
    assert _delivery_row(owner, "O1", delivery_id)["state"] == "FAILED"
    assert [a["action"] for a in _audit_rows(owner, "O1", rep_id)] == [
        "QUEUE",
        "FAILED",
    ]


def test_gate_adapter_timeout_missing_ref_and_reject_classification(
    owner, client: TestClient, fixed_clock, caplog: pytest.LogCaptureFixture
):
    """응답 유실(TimeoutError)·증빙 누락은 UNKNOWN, 확정 거절은 FAILED로 분류하고 원문 로그를 남기지 않는다."""
    from modules.delivery.worker import claim, dispatch

    caplog.set_level(logging.DEBUG)

    # 1) 응답 유실(TimeoutError) → UNKNOWN
    rid1, sec1 = _make_recipient(owner, channel="EMAIL", masked_label="gate-to@***")
    _, rep1, _ = _make_approved_report(owner, recipient_id=rid1, channel="EMAIL")
    did1, _ = _queue_via_api(client, rep1)
    sink1 = MockSink("EMAIL")
    att1 = claim(fixed_clock.now())
    assert att1 is not None and att1.delivery_id == did1
    out1 = dispatch(
        att1,
        adapters={"EMAIL": SinkAdapter(sink1, drop_response=True)},
        now=fixed_clock.now(),
    )
    assert out1.state == "UNKNOWN"
    assert out1.error_code == "PROVIDER_TIMEOUT"
    assert _delivery_row(owner, "O1", did1)["state"] == "UNKNOWN"
    assert _report_row(owner, "O1", rep1)["status"] == "APPROVED"
    assert [a["action"] for a in _audit_rows(owner, "O1", rep1)] == ["QUEUE", "UNKNOWN"]

    # 2) 접수 증빙(provider_ref) 누락 → UNKNOWN(MISSING_PROVIDER_REF)
    rid2, sec2 = _make_recipient(owner, channel="EMAIL", masked_label="gate-noref@***")
    _, rep2, _ = _make_approved_report(owner, recipient_id=rid2, channel="EMAIL")
    did2, _ = _queue_via_api(client, rep2)
    sink2 = MockSink("EMAIL")
    att2 = claim(fixed_clock.now())
    assert att2 is not None and att2.delivery_id == did2
    out2 = dispatch(
        att2,
        adapters={"EMAIL": SinkAdapter(sink2, omit_provider_ref=True)},
        now=fixed_clock.now(),
    )
    assert out2.state == "UNKNOWN"
    assert out2.error_code == "MISSING_PROVIDER_REF"
    assert _delivery_row(owner, "O1", did2)["state"] == "UNKNOWN"
    assert _report_row(owner, "O1", rep2)["status"] == "APPROVED"

    # 3) 어댑터 확정 미접수 → FAILED
    rid3, sec3 = _make_recipient(owner, channel="EMAIL", masked_label="gate-rej@***")
    _, rep3, _ = _make_approved_report(owner, recipient_id=rid3, channel="EMAIL")
    did3, _ = _queue_via_api(client, rep3)
    sink3 = MockSink("EMAIL")
    att3 = claim(fixed_clock.now())
    assert att3 is not None and att3.delivery_id == did3
    out3 = dispatch(
        att3,
        adapters={"EMAIL": SinkAdapter(sink3, reject_code="SMTP_550")},
        now=fixed_clock.now(),
    )
    assert out3.state == "FAILED"
    assert out3.error_code == "SMTP_550"
    assert sink3.count == 0
    assert _delivery_row(owner, "O1", did3)["state"] == "FAILED"
    assert [a["action"] for a in _audit_rows(owner, "O1", rep3)] == ["QUEUE", "FAILED"]

    for sec in (sec1, sec2, sec3):
        assert sec not in caplog.text
