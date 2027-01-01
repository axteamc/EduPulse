"""CQ3 승인부터 실제 워커 결과까지 세 목적지를 구분한다."""

import logging
from uuid import uuid4

import pytest
from modules.delivery.adapters import DeliveryPayload, DeliveryRejectedError

from tests.hardening.c.sinks.answers import prepare
from tests.hardening.c.sinks.checks import dispatch, inspect_record, observe
from tests.hardening.c.sinks.support import ROUTING, Sinks, laboratory

ROUTES = ("personal", "office", "slack")
CASES = (
    "normal",
    "withdraw",
    "revoked",
    "missing",
    "unavailable",
    "report_hash",
    "delivery_hash",
)


def test_g1_separate_inboxes():
    sinks = Sinks()
    receipts = set()
    for name in ROUTES:
        channel, ref, destination = ROUTING[name]
        payload = DeliveryPayload(uuid4(), channel, ref, name, "a" * 64)
        for _ in range(2):
            result = sinks.adapters[channel].send(payload)
            assert result.status == "ACCEPTED" and result.provider_ref
            receipts.add(result.provider_ref)
        assert [item.payload for item in sinks.boxes[destination]] == [payload] * 2
    assert len(receipts) == len(sinks.calls) == 6
    for actual, declared, target in (
        ("EMAIL", "EMAIL", "unknown"),
        ("EMAIL", "SLACK", ROUTING["personal"][1]),
        ("EMAIL", "EMAIL", ROUTING["slack"][1]),
    ):
        with pytest.raises(DeliveryRejectedError):
            sinks.adapters[actual].send(
                DeliveryPayload(uuid4(), declared, target, "", "")
            )
    assert len(sinks.calls) == 9
    assert [len(box) for box in sinks.boxes.values()] == [2, 2, 2]


def test_g1_isolated_pending():
    with laboratory() as lab:
        state = lab.read()
        assert len(state["reports"]) == 4
        assert len(state["audit"]) == 12
        assert not state["deliveries"] and not state["attempts"]
        for name in ROUTES:
            row = state["reports"][lab.ids[name],]
            assert (row["status"], row["version"]) == ("PENDING", 3)
            recipient = state["recipients"][row["recipient_id"],]
            assert recipient["channel"] == ("SLACK" if name == "slack" else "EMAIL")
            assert recipient["user_id"] == ("U-4" if name == "personal" else None)


@pytest.mark.parametrize("case", CASES)
def test_g2_queue(case):
    with laboratory() as lab:
        for name in ROUTES:
            expected = prepare(lab, name, case)
            assert expected.digest and not lab.sinks.calls


@pytest.mark.parametrize("case", (*CASES, "reject"))
def test_g3_dispatch(case, caplog, capfd):
    with observe(caplog, capfd), laboratory() as lab:
        for name in ROUTES:
            expected = prepare(lab, name, case)
            dispatch(lab, expected, case)
            if case == "reject":
                assert any(
                    str(expected.delivery) in record.getMessage()
                    and "code=PROVIDER_REJECTED" in record.getMessage()
                    for record in caplog.records
                )
        assert len(lab.sinks.calls) == (3 if case in ("normal", "reject") else 0)


def test_g3_detect_sensitive_logs():
    for _, ref, destination in ROUTING.values():
        for value in (ref, destination):
            record = logging.makeLogRecord({"msg": "rejected %s", "args": (value,)})
            with pytest.raises(AssertionError, match="노출"):
                inspect_record(record)
