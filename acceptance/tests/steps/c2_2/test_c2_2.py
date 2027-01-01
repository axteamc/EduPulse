import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

import pytest
from app import clock
from fastapi.testclient import TestClient
from main import app
from modules.delivery.adapters import AdapterResult
from modules.delivery.worker import expire_leases, run_once
from sqlalchemy import text

from tests.support import draft as draft_fixtures
from tests.support.draft import _seed_draft_report
from tests.support.draft import owner as _owner
from tests.support.http import assert_contract, assert_error, auth

pytestmark = pytest.mark.usefixtures("owner")
owner = _owner
BASE = "/api/v1/orgs"
START = datetime(2026, 1, 1, tzinfo=UTC)
END = START + timedelta(days=90)


@pytest.fixture
def client():
    with TestClient(app) as local:
        yield local


def period(start=START, end=END):
    return {"from": start.isoformat(), "until": end.isoformat()}


def add_audit(db, org, report, version, at):
    db.execute(
        text("""INSERT INTO report_audit_logs
            (org_id, report_id, version, action, after_status, request_id, body_hash, recorded_at)
            VALUES (:org, :id, :v, 'EDIT', 'DRAFT', :req, repeat('a', 64), :at)"""),
        {"org": org, "id": report, "v": version, "req": uuid4(), "at": at},
    )


def add_call(db, org, generation, call_id, price, at):
    db.execute(
        text("""INSERT INTO llm_call_logs
            (org_id, id, generation_id, request_id, provider, model, template_version,
             prompt_digest, safe_input, safe_output, tokens_in, tokens_out, price_in,
             price_out, started_at, latency_ms, result, error_code)
            VALUES (:org, :id, :gen, :req, 'demo', 'fixture', 'v1', repeat('b', 64),
                    'masked summary', NULL, 100, 0, :price, 1, :at, 42, 'TIMEOUT',
                    'MODEL_TIMEOUT')"""),
        {
            "org": org,
            "id": call_id,
            "gen": generation,
            "req": uuid4(),
            "price": price,
            "at": at,
        },
    )


def test_t1_audit_period_secondary_keys_and_cursor_context(client, owner):
    report = _seed_draft_report(owner)["report_id"]
    other = _seed_draft_report(owner)["report_id"]
    with owner.begin() as db:
        for version, at in [
            (2, START),
            (3, START),
            (4, END),
            (5, START - timedelta(microseconds=1)),
        ]:
            add_audit(db, "O1", report, version, at)
        add_audit(db, "O1", other, 2, START)
    headers = auth(client, "r1")
    url = f"{BASE}/O1/audit"
    query = period() | {"reportId": str(report), "limit": 1}
    first = client.get(url, headers=headers, params=query)
    assert first.status_code == 200, first.text
    assert_contract(first, "audit")
    data = first.json()
    assert [
        (item["reportId"], item["version"], item["recordedAt"])
        for item in data["items"]
    ] == [(str(report), 3, "2026-01-01T00:00:00Z")]
    after = data["nextCursor"]
    assert isinstance(after, str)
    alternate = query | {"from": "2026-01-01T09:00:00+09:00", "cursor": after}
    last = client.get(url, headers=headers, params=alternate)
    assert last.status_code == 200, last.text
    assert_contract(last, "audit")
    assert [item["version"] for item in last.json()["items"]] == [2]
    assert last.json()["nextCursor"] is None
    for changed in (
        {"cursor": "invalid"},
        {"cursor": after, "reportId": str(other)},
        {
            "cursor": after,
            "from": (START - timedelta(seconds=1)).isoformat(),
            "until": (END - timedelta(seconds=1)).isoformat(),
        },
    ):
        error = client.get(url, headers=headers, params=query | changed)
        assert_error(error, 422, "INVALID_CURSOR", "cursor")
    for start, end, field in (
        (START.isoformat(), (END + timedelta(microseconds=1)).isoformat(), "until"),
        (END.isoformat(), START.isoformat(), "until"),
        ("2026-01-01T00:00:00", END.isoformat(), "from"),
        ("2026-01-01", END.isoformat(), "from"),
    ):
        error = client.get(
            url, headers=headers, params=query | {"from": start, "until": end}
        )
        assert_error(error, 422, "INVALID_INPUT", field)
    with owner.connect() as db:
        assert (
            db.scalar(
                text("SELECT count(*) FROM report_audit_logs WHERE report_id=:id"),
                {"id": report},
            )
            == 5
        )


def test_t2_usage_full_period_roles_and_masked_projection(client, owner):
    draft = _seed_draft_report(owner)
    second = _seed_draft_report(owner)
    foreign = _seed_draft_report(owner, org="O2")
    at = START + timedelta(days=3)
    rows = [
        (draft, 0, at),
        (draft, None, at),
        (second, 15, at),
        (foreign, 99, at),
        (draft, 60, END),
    ]
    ids = [uuid4() for _ in rows]
    with owner.begin() as db:
        for call_id, (item, price, stamp) in zip(ids, rows, strict=True):
            add_call(db, item["org"], item["generation_id"], call_id, price, stamp)
    query = period(at, END)
    calls_url, usage_url = (f"{BASE}/O1/{path}" for path in ("llm-calls", "llm-usage"))
    for name in ("r1", "p1"):
        headers = auth(client, name)
        for url in (calls_url, usage_url):
            assert_error(
                client.get(url, headers=headers, params=query), 403, "FORBIDDEN"
            )
    headers = auth(client, "admin")
    filtered = query | {"generationId": str(draft["generation_id"])}
    calls = client.get(calls_url, headers=headers, params=filtered)
    assert calls.status_code == 200, calls.text
    assert_contract(calls, "calls")
    items = {row["id"]: row for row in calls.json()["items"]}
    assert set(items) == {str(i) for i in ids[:2]}
    assert items[str(ids[0])]["costUsd"] == 0
    assert items[str(ids[1])]["costUsd"] is None
    assert items[str(ids[0])]["safeInput"] == "masked summary"
    assert items[str(ids[0])]["latencyMs"] == 42
    assert items[str(ids[0])]["errorCode"] == "MODEL_TIMEOUT"
    assert str(draft["recipient_id"]) not in calls.text
    assert "secret://" not in calls.text
    assert "b" * 64 not in calls.text
    for generation_id in (foreign["generation_id"], uuid4()):
        error = client.get(
            calls_url,
            headers=headers,
            params=query | {"generationId": str(generation_id)},
        )
        assert_error(error, 404, "NOT_FOUND")
    usage = client.get(usage_url, headers=headers, params=query)
    assert usage.status_code == 200, usage.text
    assert_contract(usage, "usage")
    assert usage.json() == {"calls": 3, "knownCostUsd": 0.0015, "unknownCostCount": 1}
    with owner.connect() as db:
        assert (
            db.scalar(
                text("SELECT count(*) FROM llm_call_logs WHERE generation_id=:id"),
                {"id": draft["generation_id"]},
            )
            == 3
        )


@pytest.fixture
def receiver():
    received = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            # The synthetic receiver keeps payloads in memory for assertions only.
            return

        def do_POST(self):
            received.append(
                json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            )
            self.send_response(202)
            self.end_headers()
            self.wfile.write(b"local-receipt-c22")

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server.server_port, received
        finally:
            server.shutdown()
            thread.join()


def test_t3_actual_approval_worker_receiver_lease_and_reconcile(
    client, owner, receiver, monkeypatch
):
    at = START + timedelta(days=10)
    # The shared worker claims the oldest queue entry. Keep other Step fixtures intact.
    with owner.connect() as db:
        earliest = db.scalar(text("SELECT min(created_at) FROM deliveries"))
    if earliest is not None:
        at = min(at, earliest - timedelta(days=1))
    fixed = clock.FixedClock(at)
    monkeypatch.setattr(clock, "CLOCK", fixed)
    created_at = at - timedelta(seconds=1)
    with monkeypatch.context() as seed_clock:
        seed_clock.setattr(draft_fixtures, "FIXED_NOW", created_at)
        draft = _seed_draft_report(owner)
    report_id = draft["report_id"]
    report = f"{BASE}/O1/reports/{report_id}"
    for role, action, version, status in [
        ("r1", "submit", 1, 200),
        ("p1", "approve", 2, 200),
        ("p1", "send", 3, 202),
    ]:
        changed = client.post(
            f"{report}/{action}",
            headers=auth(client, role, key=True),
            json={"version": version},
        )
        assert changed.status_code == status, changed.text

    with owner.connect() as db:
        approval_hash = db.scalar(
            text("SELECT approval_hash FROM reports WHERE org_id='O1' AND id=:id"),
            {"id": report_id},
        )
    assert len(approval_hash) == 64
    delivery_id = changed.json()["deliveryId"]
    port, received = receiver
    accepted, release = Event(), Event()

    class LocalAdapter:
        def send(self, payload):
            request = Request(
                f"http://127.0.0.1:{port}/receive",
                data=json.dumps(payload.to_wire()).encode(),
                method="POST",
            )
            with urlopen(request, timeout=5) as response:
                ref = response.read().decode()
            accepted.set()
            if not release.wait(15):
                raise TimeoutError
            return AdapterResult("ACCEPTED", provider_ref=ref)

    delivery = f"{BASE}/O1/deliveries/{delivery_id}"
    admin = auth(client, "admin")
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(run_once, at, adapters={"EMAIL": LocalAdapter()})
        try:
            assert accepted.wait(10)
            assert received == [
                {
                    "deliveryId": delivery_id,
                    "channel": "EMAIL",
                    "targetRef": f"secret://b21/{draft['recipient_id']}",
                    "body": draft["body"],
                    "approvalHash": approval_hash,
                }
            ]
            fixed.advance(seconds=61)
            assert expire_leases(fixed.now()) == 1
            unknown = client.get(delivery, headers=admin)
            assert unknown.json()["state"] == "UNKNOWN"
            reconciled = client.post(
                f"{delivery}/reconcile",
                headers=auth(client, "admin", key=True),
                json={
                    "version": 5,
                    "outcome": "ACCEPTED",
                    "evidenceRef": "local-receipt-c22",
                },
            )
            assert reconciled.status_code == 200, reconciled.text
            assert reconciled.json()["status"] == "SENT"
        finally:
            release.set()
        late = pending.result(timeout=5)
        assert late.applied is False
    assert len(received) == 1
    detail = client.get(delivery, headers=admin)
    assert_contract(detail, "delivery")
    assert detail.json()["state"] == "ACCEPTED"
    assert detail.json()["providerRef"] == "local-receipt-c22"
    assert [(a["attemptNo"], a["outcome"]) for a in detail.json()["attempts"]] == [
        (1, "UNKNOWN")
    ]
    assert "secret://" not in detail.text
    audit = client.get(
        f"{BASE}/O1/audit",
        headers=admin,
        params=period(created_at, at + timedelta(days=1))
        | {"reportId": str(report_id)},
    )
    assert audit.status_code == 200, audit.text
    assert_contract(audit, "audit")
    assert [
        (r["version"], r["action"], r["afterStatus"]) for r in audit.json()["items"]
    ] == [
        (6, "RECONCILE", "SENT"),
        (5, "UNKNOWN", "APPROVED"),
        (4, "QUEUE", "APPROVED"),
        (3, "APPROVE", "APPROVED"),
        (2, "SUBMIT", "PENDING"),
        (1, "CREATE", "DRAFT"),
    ]


def test_g1_thirty_one_ties_for_audit_and_calls(client, owner):
    # Use a dedicated interval so the fixture is isolated from all other tests.
    at = START + timedelta(days=20)
    drafts = [_seed_draft_report(owner) for _ in range(2)]
    audit_keys = sorted(
        (str(item["report_id"]), -version)
        for item, versions in zip(drafts, (range(2, 18), range(2, 17)), strict=True)
        for version in versions
    )
    call_ids = [UUID(int=index + 1000) for index in range(31)]
    with owner.begin() as db:
        for report, reverse_version in reversed(audit_keys):
            add_audit(db, "O1", UUID(report), -reverse_version, at)
        for call_id in reversed(call_ids):
            add_call(db, "O1", drafts[0]["generation_id"], call_id, 0, at)
    admin = auth(client, "admin")
    for path, expected, key in (
        ("audit", audit_keys, lambda row: (row["reportId"], -row["version"])),
        ("llm-calls", list(map(str, call_ids)), lambda row: row["id"]),
    ):
        url = f"{BASE}/O1/{path}"
        query = period(at, at + timedelta(seconds=1))
        first = client.get(url, headers=admin, params=query)
        assert first.status_code == 200, first.text
        data = first.json()
        assert len(data["items"]) == 30
        assert isinstance(data["nextCursor"], str)
        last = client.get(
            url, headers=admin, params=query | {"cursor": data["nextCursor"]}
        )
        assert last.status_code == 200, last.text
        assert len(last.json()["items"]) == 1
        assert last.json()["nextCursor"] is None
        assert [key(row) for row in data["items"] + last.json()["items"]] == expected


def test_g2_zero_usage_and_all_unknown_do_not_merge(client, owner):
    at = START + timedelta(days=40)
    draft = _seed_draft_report(owner)
    with owner.begin() as db:
        add_call(db, "O1", draft["generation_id"], uuid4(), 0, at)
        add_call(
            db, "O1", draft["generation_id"], uuid4(), None, at + timedelta(days=1)
        )
    headers = auth(client, "admin")
    url = f"{BASE}/O1/llm-usage"
    for offset, expected in [(0, (1, 0)), (1, (1, 1)), (2, (0, 0))]:
        start = at + timedelta(days=offset)
        result = client.get(
            url, headers=headers, params=period(start, start + timedelta(days=1))
        )
        assert result.status_code == 200, result.text
        assert result.json() == {
            "calls": expected[0],
            "knownCostUsd": 0,
            "unknownCostCount": expected[1],
        }


def test_g3_existing_admin_session_loses_log_access_when_disabled(client, owner):
    headers = auth(client, "admin")
    url = f"{BASE}/O1/llm-calls"
    result = client.get(url, headers=headers, params=period())
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "no-store"
    try:
        with owner.begin() as db:
            db.execute(
                text(
                    "UPDATE accounts SET active=false WHERE email='admin@example.test'"
                )
            )
        forbidden = client.get(url, headers=headers, params=period())
        assert_error(forbidden, 401, "INVALID_TOKEN")
        assert "items" not in forbidden.json()
    finally:
        with owner.begin() as db:
            db.execute(
                text("UPDATE accounts SET active=true WHERE email='admin@example.test'")
            )
