"""C1.1 주소록과 발송 접수 시험 (T1~T3, G1~G3).

실발송 없이 합성 자료와 승인본 fixture(B2.1 전)를 사용한다.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
import json
import socket
from uuid import UUID, uuid4

import pytest
from app.db import engine
from app.errors import DomainError
from core.ports import Actor, Scope, approval_digest
from fastapi.testclient import TestClient
from main import app
from sqlalchemy import create_engine, event as sql_event, text

from tests.support.http import assert_contract, assert_error, auth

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
    recipient_id: UUID | None = None,
    user_id: str | None = None,
    channel: str = "EMAIL",
    masked_label: str = "org-mail@***",
    version: int = 1,
    active: bool = True,
    consent_at: datetime | None = datetime(2025, 3, 2, 15, 0, tzinfo=UTC),
    revoked_at: datetime | None = None,
) -> UUID:
    rid = recipient_id or uuid4()
    with owner.begin() as db:
        db.execute(
            text(
                """INSERT INTO recipients
                (org_id, id, user_id, channel, masked_label, secret_ref,
                 version, active, consent_at, revoked_at)
                VALUES (:org, :id, :user_id, :channel, :label, :secret,
                        :version, :active, :consent_at, :revoked_at)"""
            ),
            {
                "org": org,
                "id": rid,
                "user_id": user_id,
                "channel": channel,
                "label": masked_label,
                "secret": f"secret-raw/{org}/{rid}/do-not-leak@example.test",
                "version": version,
                "active": active,
                "consent_at": consent_at,
                "revoked_at": revoked_at,
            },
        )
    return rid


def _make_report(
    owner,
    *,
    org: str = "O1",
    recipient_id: UUID,
    recipient_version: int = 1,
    channel: str = "EMAIL",
    status: str = "APPROVED",
    version: int = 3,
    body: str = "주간 학습 요약 본문입니다.",
    renderer_version: str | None = "v1",
    corrupt_hash: bool = False,
) -> UUID:
    author_email = "r1@example.test" if org == "O1" else "r2@example.test"
    approver_email = "p1@example.test" if org == "O1" else "p2@example.test"
    author_id = _account_id(owner, author_email)
    approver_id = _account_id(owner, approver_email)
    batch_id = _seed_batch_id(owner, org)
    gen_id = uuid4()
    rep_id = uuid4()
    facts: dict[str, object] = {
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
    }
    if renderer_version is not None:
        facts["rendererVersion"] = renderer_version

    approved_by = None
    approved_at = None
    approval_hash = None
    rejection_reason = None
    if status == "APPROVED":
        approved_by = approver_id
        approved_at = datetime(2025, 3, 2, 16, 0, tzinfo=UTC)
        if corrupt_hash:
            approval_hash = "0" * 64
        elif renderer_version is not None:
            approval_hash = approval_digest(
                {
                    "body": body,
                    "facts": facts,
                    "channel": channel,
                    "recipientId": str(recipient_id),
                    "recipientVersion": recipient_version,
                    "rendererVersion": renderer_version,
                }
            )
        else:
            approval_hash = "f" * 64
    elif status == "REJECTED":
        rejection_reason = "근거 수치 재확인 필요"

    with owner.begin() as db:
        db.execute(
            text(
                """INSERT INTO generations
                (org_id, kind, id, batch_id, creator_id, week_start, course_id,
                 recipient_id, recipient_version, facts, metric_version, state)
                VALUES (:org,'ORG_SUMMARY', :id, :batch_id, :creator_id, :week_start, :course_id,
                        :recipient_id, :recipient_version, CAST(:facts AS jsonb),
                        'v1', 'SUCCEEDED')"""
            ),
            {
                "org": org,
                "id": gen_id,
                "batch_id": batch_id,
                "creator_id": author_id,
                "week_start": WEEK_START,
                "course_id": f"C-{rep_id.hex[:8]}",
                "recipient_id": recipient_id,
                "recipient_version": recipient_version,
                "facts": json.dumps(facts),
            },
        )
        db.execute(
            text(
                """INSERT INTO reports
                (org_id, kind, id, generation_id, parent_id, author_id, week_start, course_id,
                 recipient_id, recipient_version, status, version, body,
                 approved_by, approved_at, approval_hash, sent_at, rejection_reason)
                VALUES (:org,'ORG_SUMMARY', :id, :gen_id, NULL, :author_id, :week_start, :course_id,
                        :recipient_id, :recipient_version, :status, :version, :body,
                        :approved_by, :approved_at, :approval_hash, NULL, :rejection_reason)"""
            ),
            {
                "org": org,
                "id": rep_id,
                "gen_id": gen_id,
                "author_id": author_id,
                "week_start": WEEK_START,
                "course_id": f"C-{rep_id.hex[:8]}",
                "recipient_id": recipient_id,
                "recipient_version": recipient_version,
                "status": status,
                "version": version,
                "body": body,
                "approved_by": approved_by,
                "approved_at": approved_at,
                "approval_hash": approval_hash,
                "rejection_reason": rejection_reason,
            },
        )
    return rep_id


def _counts(owner, org: str, report_id: UUID) -> tuple[int, int, int]:
    with owner.connect() as db:
        deliveries = db.scalar(
            text(
                "SELECT count(*) FROM deliveries WHERE org_id=:org AND report_id=:rid"
            ),
            {"org": org, "rid": report_id},
        )
        audits = db.scalar(
            text(
                "SELECT count(*) FROM report_audit_logs WHERE org_id=:org AND report_id=:rid"
            ),
            {"org": org, "rid": report_id},
        )
        ver = db.scalar(
            text("SELECT version FROM reports WHERE org_id=:org AND id=:rid"),
            {"org": org, "rid": report_id},
        )
    return int(deliveries or 0), int(audits or 0), int(ver or 0)


def _no_external_connect(monkeypatch):
    real_connect = socket.socket.connect
    db_ips = {
        info[4][0] for info in socket.getaddrinfo("db", 5432, type=socket.SOCK_STREAM)
    } | {"127.0.0.1", "::1"}
    external: list[object] = []

    def guarded(self, address):
        host = address[0] if isinstance(address, tuple) and address else address
        if host not in db_ips:
            external.append(address)
            raise AssertionError(f"unexpected external connect: {address}")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)
    return external


def test_t1_unapproved_states_and_version_conflict(client, owner, monkeypatch):
    external = _no_external_connect(monkeypatch)
    rid = _make_recipient(owner, org="O1")
    for status, ver in (("DRAFT", 1), ("PENDING", 2), ("REJECTED", 2)):
        rep = _make_report(owner, recipient_id=rid, status=status, version=ver)
        res = client.post(
            f"/api/v1/orgs/O1/reports/{rep}/send",
            headers=auth(client, "p1", key=True),
            json={"version": ver},
        )
        assert_error(res, 400, "INVALID_STATE")
        assert _counts(owner, "O1", rep) == (0, 0, ver)

    # 이전 버전은 409 VERSION_CONFLICT가 상태 검사보다 우선한다.
    draft = _make_report(owner, recipient_id=rid, status="DRAFT", version=2)
    res_old = client.post(
        f"/api/v1/orgs/O1/reports/{draft}/send",
        headers=auth(client, "p1", key=True),
        json={"version": 1},
    )
    assert_error(res_old, 409, "VERSION_CONFLICT")
    assert _counts(owner, "O1", draft) == (0, 0, 2)

    # 승인 지문 불일치 및 rendererVersion 누락 차단.
    bad_hash = _make_report(
        owner, recipient_id=rid, status="APPROVED", corrupt_hash=True
    )
    res_hash = client.post(
        f"/api/v1/orgs/O1/reports/{bad_hash}/send",
        headers=auth(client, "p1", key=True),
        json={"version": 3},
    )
    assert_error(res_hash, 400, "INVALID_STATE")
    assert _counts(owner, "O1", bad_hash) == (0, 0, 3)

    no_renderer = _make_report(
        owner, recipient_id=rid, status="APPROVED", renderer_version=None
    )
    res_rend = client.post(
        f"/api/v1/orgs/O1/reports/{no_renderer}/send",
        headers=auth(client, "p1", key=True),
        json={"version": 3},
    )
    assert_error(res_rend, 400, "INVALID_STATE")
    assert _counts(owner, "O1", no_renderer) == (0, 0, 3)
    assert external == []


def test_t2_idempotent_concurrent_and_conflict(client, owner):
    rid = _make_recipient(owner, org="O1")
    rep = _make_report(owner, recipient_id=rid, status="APPROVED", version=3)
    headers = auth(client, "p1", key=True)
    url = f"/api/v1/orgs/O1/reports/{rep}/send"

    def call(_):
        with TestClient(app) as c:
            r = c.post(url, headers=headers, json={"version": 3})
            return r.status_code, r.json(), r

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(call, range(20)))

    accepted = [(b, r) for s, b, r in results if s == 202]
    others = [(s, b.get("code")) for s, b, _ in results if s != 202]
    assert accepted, results
    first_body, first_res = accepted[0]
    assert_contract(first_res, "send")
    assert first_body["reportId"] == str(rep)
    assert first_body["version"] == 4
    assert first_body["status"] == "APPROVED"
    assert all(b == first_body for b, _ in accepted)
    assert all(o == (409, "IN_PROGRESS") for o in others), others

    # 완료 후 같은 키로 재요청 시 동일 202 재생
    replay = client.post(url, headers=headers, json={"version": 3})
    assert replay.status_code == 202
    assert_contract(replay, "send")
    assert replay.json() == first_body

    # 저장 불변식: deliveries 1건, version 4, audit 1건
    assert _counts(owner, "O1", rep) == (1, 1, 4)

    # 같은 키, 다른 본문 -> 409 KEY_REUSED
    reused = client.post(url, headers=headers, json={"version": 4})
    assert_error(reused, 409, "KEY_REUSED")

    # 다른 새 키, 이미 등록된 건(최신 버전 4) -> 409 DELIVERY_EXISTS
    dup = client.post(url, headers=auth(client, "p1", key=True), json={"version": 4})
    assert_error(dup, 409, "DELIVERY_EXISTS")
    assert _counts(owner, "O1", rep) == (1, 1, 4)

    # 발송 상태 조회 200 Delivery (쓰기 SQL 0회)
    statements: list[str] = []

    def capture(conn, cur, stmt, params, ctx, many):
        statements.append(stmt.split()[0].upper())

    delivery_id = first_body["deliveryId"]
    get_headers = auth(client, "r1")
    sql_event.listen(engine, "before_cursor_execute", capture)
    try:
        detail = client.get(
            f"/api/v1/orgs/O1/deliveries/{delivery_id}", headers=get_headers
        )
    finally:
        sql_event.remove(engine, "before_cursor_execute", capture)
    assert detail.status_code == 200, detail.text
    assert_contract(detail, "delivery")
    assert set(statements) == {"SELECT"}
    payload = detail.json()
    assert payload["id"] == delivery_id
    assert payload["reportId"] == str(rep)
    assert payload["state"] == "QUEUED"
    assert payload["attempts"] == []


def test_t3_revoked_cross_org_and_role_guards(client, owner, monkeypatch):
    external = _no_external_connect(monkeypatch)
    # 1. 수신 철회 시 400 RECIPIENT_UNAVAILABLE, 외부 호출 0, 발송 행 0
    revoked_rid = _make_recipient(
        owner, org="O1", revoked_at=datetime(2025, 3, 2, 17, 0, tzinfo=UTC)
    )
    rep_rev = _make_report(
        owner, recipient_id=revoked_rid, status="APPROVED", version=3
    )
    res_rev = client.post(
        f"/api/v1/orgs/O1/reports/{rep_rev}/send",
        headers=auth(client, "p1", key=True),
        json={"version": 3},
    )
    assert_error(res_rev, 400, "RECIPIENT_UNAVAILABLE")
    assert _counts(owner, "O1", rep_rev) == (0, 0, 3)

    # 2. 정상 접수 후 타 기관 조회 404, R/M 발송 403
    ok_rid = _make_recipient(owner, org="O1")
    rep_ok = _make_report(owner, recipient_id=ok_rid, status="APPROVED", version=3)
    for role_user in ("r1", "admin"):
        res_forbid = client.post(
            f"/api/v1/orgs/O1/reports/{rep_ok}/send",
            headers=auth(client, role_user, key=True),
            json={"version": 3},
        )
        assert_error(res_forbid, 403, "FORBIDDEN")
    assert _counts(owner, "O1", rep_ok) == (0, 0, 3)

    queued = client.post(
        f"/api/v1/orgs/O1/reports/{rep_ok}/send",
        headers=auth(client, "p1", key=True),
        json={"version": 3},
    )
    assert queued.status_code == 202
    delivery_id = queued.json()["deliveryId"]

    for path in (
        f"/api/v1/orgs/O1/deliveries/{delivery_id}",
        f"/api/v1/orgs/O2/deliveries/{delivery_id}",
    ):
        res_other = client.get(path, headers=auth(client, "p2"))
        assert_error(res_other, 404, "NOT_FOUND")

    # 3. 주소록 기관용/개인용 분리 조회 및 마스킹(secret_ref 미노출) + 커서
    org_res = client.get(
        "/api/v1/orgs/O1/recipients", headers=auth(client, "r1"), params={"limit": 1}
    )
    assert org_res.status_code == 200, org_res.text
    assert_contract(org_res, "recipients")
    assert "secret-raw" not in org_res.text
    page1 = org_res.json()
    assert len(page1["items"]) == 1
    assert page1["items"][0]["userId"] is None
    assert page1["nextCursor"] is not None

    # 다른 필터로 커서 재사용 시 422 INVALID_CURSOR
    bad_cur = client.get(
        "/api/v1/orgs/O1/recipients",
        headers=auth(client, "r1"),
        params={"userId": "U1", "cursor": page1["nextCursor"]},
    )
    assert_error(bad_cur, 422, "INVALID_CURSOR", "cursor")

    personal = client.get(
        "/api/v1/orgs/O1/recipients",
        headers=auth(client, "r1"),
        params={"userId": "U1"},
    )
    assert personal.status_code == 200
    assert_contract(personal, "recipients")
    assert personal.json()["items"]
    assert all(item["userId"] == "U1" for item in personal.json()["items"])
    assert external == []


def test_g1_same_recipient_id_cross_org_hidden(client, owner):
    from modules.delivery.exports import resolve

    shared_id = uuid4()
    only_o2_id = uuid4()
    _make_recipient(owner, org="O1", recipient_id=shared_id, masked_label="o1-masked")
    _make_recipient(owner, org="O2", recipient_id=shared_id, masked_label="o2-masked")
    _make_recipient(
        owner, org="O2", recipient_id=only_o2_id, masked_label="o2-only-secret"
    )

    scope_o1 = Scope(
        Actor(_account_id(owner, "r1@example.test"), "O1", "REQUESTER"), "O1", uuid4()
    )
    resolved = resolve(scope_o1, shared_id, 1)
    assert resolved["maskedLabel"] == "o1-masked"
    assert "secret_ref" not in resolved

    # O2에만 있는 수신처 ID를 O1 범위로 resolve 시 존재 미노출(404 NOT_FOUND)
    with pytest.raises(DomainError) as exc_info:
        resolve(scope_o1, only_o2_id, 1)
    assert exc_info.value.status == 404
    assert exc_info.value.code == "NOT_FOUND"

    # O1 사용자가 O2 경로로 주소록 조회 시 404
    res = client.get("/api/v1/orgs/O2/recipients", headers=auth(client, "r1"))
    assert_error(res, 404, "NOT_FOUND")
    assert "o2-only-secret" not in res.text


def test_g2_consent_at_list_revoked_at_queue(client, owner, monkeypatch):
    external = _no_external_connect(monkeypatch)
    learner = f"U-G2-{uuid4().hex[:6]}"
    rid = _make_recipient(
        owner, org="O1", user_id=learner, channel="EMAIL", masked_label="g2***@test"
    )
    rep = _make_report(owner, recipient_id=rid, status="APPROVED", version=3)

    # 1. 조회 시점에는 동의 상태(available=True)
    listed = client.get(
        "/api/v1/orgs/O1/recipients",
        headers=auth(client, "p1"),
        params={"userId": learner},
    )
    assert listed.status_code == 200
    assert_contract(listed, "recipients")
    items = listed.json()["items"]
    assert (
        len(items) == 1 and items[0]["id"] == str(rid) and items[0]["available"] is True
    )

    # 2. 큐 등록 직전 동의 철회
    with owner.begin() as db:
        db.execute(
            text("UPDATE recipients SET revoked_at=:at WHERE org_id='O1' AND id=:id"),
            {"at": datetime(2025, 3, 2, 18, 0, tzinfo=UTC), "id": rid},
        )

    # 3. send 요청 시 400 RECIPIENT_UNAVAILABLE, 발송 행 0, 버전 불변, 감사 0
    res = client.post(
        f"/api/v1/orgs/O1/reports/{rep}/send",
        headers=auth(client, "p1", key=True),
        json={"version": 3},
    )
    assert_error(res, 400, "RECIPIENT_UNAVAILABLE")
    assert _counts(owner, "O1", rep) == (0, 0, 3)
    assert external == []


def test_g3_rapid_clicks_and_lost_response_retry(client, owner):
    rid = _make_recipient(owner, org="O1")
    rep = _make_report(owner, recipient_id=rid, status="APPROVED", version=3)
    headers = auth(client, "p1", key=True)
    url = f"/api/v1/orgs/O1/reports/{rep}/send"

    # 연타(순차 3회) + 응답 유실 가정 후 동일 키 재시도
    responses = [
        client.post(url, headers=headers, json={"version": 3}) for _ in range(4)
    ]
    assert all(r.status_code == 202 for r in responses)
    bodies = [r.json() for r in responses]
    assert all(b == bodies[0] for b in bodies)
    assert _counts(owner, "O1", rep) == (1, 1, 4)

    delivery_id = bodies[0]["deliveryId"]
    detail = client.get(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}", headers=auth(client, "p1")
    )
    assert detail.status_code == 200
    assert_contract(detail, "delivery")
    assert detail.json()["state"] == "QUEUED"
