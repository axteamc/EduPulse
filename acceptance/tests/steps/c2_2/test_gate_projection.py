"""Independent C2.2 checks with ordinary synthetic monitoring records."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import text

from tests.support.draft import _seed_draft_report
from tests.steps.c2_2.test_c2_2 import (
    BASE,
    period,
)
from tests.steps.c2_2.test_c2_2 import client as _client
from tests.steps.c2_2.test_c2_2 import owner as _owner
from tests.support.http import assert_contract, auth

client = _client
owner = _owner
DAY = datetime(2026, 5, 15, tzinfo=UTC)


def test_gate_audit_masks_contact_in_free_text_reason(client, owner):
    draft = _seed_draft_report(owner)
    report_id = draft["report_id"]
    contact = "recipient-c22-gate@example.test"
    with owner.begin() as db:
        db.execute(
            text("""INSERT INTO report_audit_logs
                (org_id, report_id, version, action, before_status, after_status, reason,
                 request_id, body_hash, recorded_at)
                VALUES ('O1', :report, 3, 'REJECT', 'PENDING', 'REJECTED', :reason,
                        :request, repeat('a', 64), :stamp)"""),
            {
                "report": report_id,
                "reason": f"수신처 확인 요청 ({contact})",
                "request": uuid4(),
                "stamp": DAY,
            },
        )
    audit = client.get(
        f"{BASE}/O1/audit",
        headers=auth(client, "r1"),
        params=period(DAY, DAY + timedelta(days=1)) | {"reportId": str(report_id)},
    )
    assert audit.status_code == 200, audit.text
    assert_contract(audit, "audit")
    item = audit.json()["items"][0]
    assert item["action"] == "REJECT"
    assert "수신처 확인 요청" in item["reason"]
    assert contact not in item["reason"]


def test_gate_cost_preserves_eight_decimal_places_in_numeric_response(client, owner):
    draft = _seed_draft_report(owner)
    call_id = uuid4()
    with owner.begin() as db:
        db.execute(
            text("""INSERT INTO llm_call_logs
                (org_id, id, generation_id, request_id, provider, model,
                 template_version, prompt_digest, safe_input, tokens_in, tokens_out,
                 price_in, price_out, started_at, result)
                VALUES ('O1', :id, :gen, :request, 'fixture', 'fixture', 'v1',
                        repeat('b', 64), 'masked summary', 1000000000, 1,
                        100000000, 0.01, :stamp, 'OK')"""),
            {
                "id": call_id,
                "gen": draft["generation_id"],
                "request": uuid4(),
                "stamp": DAY,
            },
        )
    expected = Decimal("100000000000.00000001")
    headers = auth(client, "admin")
    query = period(DAY, DAY + timedelta(seconds=1))
    usage = client.get(f"{BASE}/O1/llm-usage", headers=headers, params=query)
    calls = client.get(
        f"{BASE}/O1/llm-calls",
        headers=headers,
        params=query | {"generationId": str(draft["generation_id"])},
    )
    assert usage.status_code == calls.status_code == 200
    assert_contract(usage, "usage")
    assert_contract(calls, "calls")
    assert json.loads(usage.text, parse_float=Decimal)["knownCostUsd"] == expected
    assert (
        json.loads(calls.text, parse_float=Decimal)["items"][0]["costUsd"] == expected
    )


def test_gate_fractional_bounds_respect_first_representable_timestamp(client, owner):
    draft = _seed_draft_report(owner)
    report_id = draft["report_id"]
    with owner.begin() as db:
        db.execute(
            text("""INSERT INTO report_audit_logs
                (org_id, report_id, version, action, after_status, request_id,
                 body_hash, recorded_at)
                VALUES ('O1', :report, 2, 'EDIT', 'DRAFT', :request,
                        repeat('a', 64), :stamp)"""),
            {"report": report_id, "request": uuid4(), "stamp": DAY},
        )
    headers = auth(client, "p1")
    audit = f"{BASE}/O1/audit"
    boundary = "2026-05-15T00:00:00.0000001Z"
    first = client.get(
        audit,
        headers=headers,
        params={
            "reportId": str(report_id),
            "from": DAY.isoformat(),
            "until": boundary,
        },
    )
    second = client.get(
        audit,
        headers=headers,
        params={
            "reportId": str(report_id),
            "from": boundary,
            "until": (DAY + timedelta(seconds=1)).isoformat(),
        },
    )
    assert first.status_code == second.status_code == 200
    assert [item["version"] for item in first.json()["items"]] == [2]
    assert second.json()["items"] == []
