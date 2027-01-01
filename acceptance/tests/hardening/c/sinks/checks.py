"""전송 전문과 선점·종료·재실행의 독립 관찰."""

import logging
import traceback
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
from unittest.mock import patch

from modules.delivery import worker
from modules.delivery.adapters import DeliveryPayload

from tests.hardening.c.sinks.answers import audit, compare, public
from tests.hardening.c.sinks.support import NOW, ROOT, ROUTING, Receipt
from tests.support.http import assert_contract

ERRORS = {
    "normal": None,
    "withdraw": "RECIPIENT_CHANGED",
    "revoked": "RECIPIENT_UNAVAILABLE",
    "missing": "APPROVAL_MISMATCH",
    "unavailable": "APPROVAL_MISMATCH",
    "report_hash": "APPROVAL_MISMATCH",
    "delivery_hash": "APPROVAL_MISMATCH",
    "reject": "PROVIDER_REJECTED",
}

SUMMARY = (
    "- 관측자 활동률 25.00% (1 ÷ 4명)\n- 평균 세션 30.00분\n"
    "- 7~13일 공백 2명 · 14일 이상 1명"
)
EVIDENCE = {
    "personal": "[근거] 2025.02.17 – 02.23 · 강좌 personal\n- 마지막 활동 2025.02.09\n- 공백 14일",
    "office": "[근거] 2025.02.17 – 02.23 · 강좌 course-b\n" + SUMMARY,
    "slack": "[근거] 2025.02.17 – 02.23 · 강좌 slack\n" + SUMMARY,
}


def inspect_record(record):
    public(vars(record))
    public(record.getMessage())
    if record.exc_info:
        public("".join(traceback.format_exception(*record.exc_info)))


@contextmanager
def observe(caplog, capfd):
    caplog.set_level(logging.DEBUG)
    try:
        yield
    finally:
        output = capfd.readouterr()
        public(output.out)
        public(output.err)
        for record in caplog.records:
            inspect_record(record)
        public(caplog.text)


def get(lab, operation, identifier):
    resource = {"delivery": "deliveries", "report": "reports"}[operation]
    response = lab.client.get(f"{ROOT}/{resource}/{identifier}", headers=lab.headers)
    public(response.text)
    assert response.status_code == 200
    assert_contract(response, operation)
    return response.json()


def check_http(lab, expected, state, number, error):
    stamp = NOW.isoformat().replace("+00:00", "Z")
    delivery = get(lab, "delivery", expected.delivery)
    assert delivery == dict(
        id=str(expected.delivery),
        reportId=str(expected.report),
        state=state,
        createdAt=stamp,
        acceptedAt=None if error else stamp,
        providerRef=number,
        errorCode=error,
        practice=False,
        attempts=[
            dict(
                attemptNo=1,
                startedAt=stamp,
                endedAt=stamp,
                outcome=state,
                errorCode=error,
            )
        ],
    )
    if error is None:
        report = get(lab, "report", expected.report)
        assert report["reportId"] == str(expected.report)
        assert report["deliveryId"] == str(expected.delivery)
        assert (report["status"], report["version"], report["sentAt"]) == (
            "SENT",
            6,
            stamp,
        )
        for field in ("recipientId", "recipientVersion", "body", "facts"):
            assert report[field] == expected.source[field]


def claim(lab, state, expected):
    attempt = worker.claim()
    assert attempt and attempt.delivery_id == expected.delivery
    assert attempt.report_id == expected.report and attempt.attempt_no == 1
    row = state["deliveries"][expected.delivery,]
    row.update(state="SENDING", lease_until=NOW + timedelta(seconds=60))
    state["attempts"][expected.delivery, 1] = dict(
        org_id=row["org_id"],
        delivery_id=expected.delivery,
        attempt_no=1,
        started_at=NOW,
        ended_at=None,
        outcome="SENDING",
        error_code=None,
        provider_ref=None,
    )
    compare(lab, state)
    return attempt


def dispatch(lab, expected, case):
    state = lab.read()
    sinks = lab.sinks
    boxes, calls = deepcopy(sinks.boxes), list(sinks.calls)
    error = ERRORS[case]
    outcome = "FAILED" if error else "ACCEPTED"
    channel, ref, destination = ROUTING[expected.name]
    message = EVIDENCE[expected.name] + "\n\n" + expected.source["body"]
    payload = DeliveryPayload(expected.delivery, channel, ref, message, expected.digest)
    number = None
    if case in ("normal", "reject"):
        calls.append((channel, payload))
    if case == "normal":
        number = f"receipt-{len(calls)}"
        boxes[destination].append(Receipt(payload, number))
    sinks.reject = case == "reject"
    attempt = claim(lab, state, expected)
    if case == "unavailable":
        with patch.object(worker, "render_message", side_effect=ValueError) as render:
            result = worker.dispatch(attempt)
            render.assert_called_once_with(
                expected.source["facts"], expected.source["body"]
            )
    else:
        result = worker.dispatch(attempt)
    assert result.applied and result.delivery_id == expected.delivery
    assert (result.state, result.error_code, result.provider_ref) == (
        outcome,
        error,
        number,
    )
    assert result.attempt_no == 1
    assert sinks.calls == calls and sinks.boxes == boxes
    accepted = None if error else NOW
    state["attempts"][expected.delivery, 1].update(
        ended_at=NOW, outcome=outcome, error_code=error, provider_ref=number
    )
    state["deliveries"][expected.delivery,].update(
        lease_until=None,
        state=outcome,
        accepted_at=accepted,
        provider_ref=number,
        error_code=error,
    )
    state["reports"][expected.report,].update(
        status="APPROVED" if error else "SENT",
        version=6,
        sent_at=accepted,
        updated_at=NOW,
    )
    state["audit"][expected.report, 6] = audit(
        expected.report,
        6,
        None,
        outcome,
        expected.request,
        expected.source["body"],
        error,
    )
    compare(lab, state)
    check_http(lab, expected, outcome, number, error)
    assert worker.run_once() is None
    compare(lab, state)
    assert sinks.calls == calls and sinks.boxes == boxes
