"""C1.1 관문 시험: 계약 위반·입력 타입·저장 불변식·수신처 상태·권한/격리·만료 경계."""

from datetime import UTC, datetime, timedelta
import hashlib
import json
from uuid import UUID, uuid4

import pytest
from app import clock
from app.errors import DomainError
from core.ports import Actor, Scope, approval_digest
from fastapi.testclient import TestClient
from main import app
from modules.delivery.exports import resolve
from sqlalchemy import create_engine, text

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
    masked_label: str = "gate-mail@***",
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
                "secret": f"secret-gate/{org}/{rid}/raw@example.test",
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
    body: str = "관문 검증용 주간 학습 요약 본문입니다.",
    renderer_version: str | None = "v1",
) -> tuple[UUID, str | None]:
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
    sent_at = None
    if status in ("APPROVED", "SENT"):
        approved_by = approver_id
        approved_at = datetime(2025, 3, 2, 16, 0, tzinfo=UTC)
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
    if status == "SENT":
        sent_at = datetime(2025, 3, 2, 17, 0, tzinfo=UTC)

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
                "course_id": f"G-{rep_id.hex[:8]}",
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
                        :approved_by, :approved_at, :approval_hash, :sent_at, NULL)"""
            ),
            {
                "org": org,
                "id": rep_id,
                "gen_id": gen_id,
                "author_id": author_id,
                "week_start": WEEK_START,
                "course_id": f"G-{rep_id.hex[:8]}",
                "recipient_id": recipient_id,
                "recipient_version": recipient_version,
                "status": status,
                "version": version,
                "body": body,
                "approved_by": approved_by,
                "approved_at": approved_at,
                "approval_hash": approval_hash,
                "sent_at": sent_at,
            },
        )
    return rep_id, approval_hash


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


def test_gate_send_rejects_non_integer_version(client, owner):
    """OpenAPI Version.version은 integer다. JSON boolean(true)과 문자열은 422로 거절되어야 한다."""
    rid = _make_recipient(owner, org="O1")
    rep, _ = _make_report(owner, recipient_id=rid, status="APPROVED", version=1)
    for bad in (True, "1"):
        res = client.post(
            f"/api/v1/orgs/O1/reports/{rep}/send",
            headers=auth(client, "p1", key=True),
            json={"version": bad},
        )
        assert_error(res, 422, "INVALID_INPUT", "version")
    assert _counts(owner, "O1", rep) == (0, 0, 1)


def test_gate_send_concurrent_different_keys_single_delivery(client, owner):
    """서로 다른 Idempotency-Key 10건이 같은 APPROVED 보고서로 동시 경쟁해도 1건만 접수된다."""
    from concurrent.futures import ThreadPoolExecutor

    rid = _make_recipient(owner, org="O1")
    rep, _ = _make_report(owner, recipient_id=rid, status="APPROVED", version=3)
    url = f"/api/v1/orgs/O1/reports/{rep}/send"
    token_hdr = auth(client, "p1", key=False)

    def call(_):
        with TestClient(app) as c:
            r = c.post(
                url,
                headers=token_hdr | {"Idempotency-Key": str(uuid4())},
                json={"version": 3},
            )
            return r.status_code, r.json()

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(call, range(10)))

    ok = [b for s, b in results if s == 202]
    conflicts = [(s, b.get("code")) for s, b in results if s != 202]
    assert len(ok) == 1, results
    assert len(conflicts) == 9
    assert all(c == (409, "VERSION_CONFLICT") for c in conflicts), conflicts
    assert _counts(owner, "O1", rep) == (1, 1, 4)


def test_gate_send_audit_and_delivery_invariants(client, owner):
    """정상 send 후 deliveries·report_audit_logs의 핵심 필드와 request_id/body_hash를 검증한다."""
    rid = _make_recipient(owner, org="O1")
    body_text = "정확한 본문 해시 검증용 리포트"
    rep, expected_hash = _make_report(
        owner, recipient_id=rid, status="APPROVED", version=3, body=body_text
    )
    headers = auth(client, "p1", key=True)
    req_key = UUID(headers["Idempotency-Key"])

    res = client.post(
        f"/api/v1/orgs/O1/reports/{rep}/send",
        headers=headers,
        json={"version": 3},
    )
    assert res.status_code == 202, res.text
    assert_contract(res, "send")
    assert res.headers["X-Request-Id"] == str(req_key)
    delivery_id = UUID(res.json()["deliveryId"])

    p1_id = _account_id(owner, "p1@example.test")
    with owner.connect() as db:
        d_row = (
            db.execute(
                text(
                    "SELECT report_id, requested_by, approval_hash, state, accepted_at, provider_ref, error_code "
                    "FROM deliveries WHERE org_id='O1' AND id=:id"
                ),
                {"id": delivery_id},
            )
            .mappings()
            .one()
        )
        a_row = (
            db.execute(
                text(
                    "SELECT version, actor_id, action, before_status, after_status, reason, request_id, body_hash "
                    "FROM report_audit_logs WHERE org_id='O1' AND report_id=:rid"
                ),
                {"rid": rep},
            )
            .mappings()
            .one()
        )

    assert d_row["report_id"] == rep
    assert d_row["requested_by"] == p1_id
    assert d_row["approval_hash"] == expected_hash
    assert d_row["state"] == "QUEUED"
    assert d_row["accepted_at"] is None
    assert d_row["provider_ref"] is None
    assert d_row["error_code"] is None

    assert a_row["version"] == 4
    assert a_row["actor_id"] == p1_id
    assert a_row["action"] == "QUEUE"
    assert a_row["before_status"] == "APPROVED"
    assert a_row["after_status"] == "APPROVED"
    assert a_row["reason"] is None
    assert a_row["request_id"] == req_key
    assert a_row["body_hash"] == hashlib.sha256(body_text.encode("utf-8")).hexdigest()


def test_gate_send_rejects_recipient_changed_inactive_unconsented_and_sent(
    client, owner
):
    """수신처 버전 불일치(409), 비활성(400), 미동의(400), 이미 SENT(400) 모두 거절 + DB 무변화."""
    # 1. 수신처 버전 변경 -> 409 RECIPIENT_CHANGED
    rid_ver = _make_recipient(owner, org="O1", version=1)
    rep_ver, _ = _make_report(
        owner, recipient_id=rid_ver, recipient_version=1, status="APPROVED", version=3
    )
    with owner.begin() as db:
        db.execute(
            text("UPDATE recipients SET version=2 WHERE org_id='O1' AND id=:id"),
            {"id": rid_ver},
        )
    res_ver = client.post(
        f"/api/v1/orgs/O1/reports/{rep_ver}/send",
        headers=auth(client, "p1", key=True),
        json={"version": 3},
    )
    assert_error(res_ver, 409, "RECIPIENT_CHANGED")
    assert _counts(owner, "O1", rep_ver) == (0, 0, 3)

    # 2. 수신처 비활성(active=False) -> 400 RECIPIENT_UNAVAILABLE
    rid_inact = _make_recipient(owner, org="O1", active=False)
    rep_inact, _ = _make_report(
        owner, recipient_id=rid_inact, status="APPROVED", version=3
    )
    res_inact = client.post(
        f"/api/v1/orgs/O1/reports/{rep_inact}/send",
        headers=auth(client, "p1", key=True),
        json={"version": 3},
    )
    assert_error(res_inact, 400, "RECIPIENT_UNAVAILABLE")
    assert _counts(owner, "O1", rep_inact) == (0, 0, 3)

    # 3. 수신처 미동의(consent_at=None) -> 400 RECIPIENT_UNAVAILABLE
    rid_nocons = _make_recipient(owner, org="O1", consent_at=None)
    rep_nocons, _ = _make_report(
        owner, recipient_id=rid_nocons, status="APPROVED", version=3
    )
    res_nocons = client.post(
        f"/api/v1/orgs/O1/reports/{rep_nocons}/send",
        headers=auth(client, "p1", key=True),
        json={"version": 3},
    )
    assert_error(res_nocons, 400, "RECIPIENT_UNAVAILABLE")
    assert _counts(owner, "O1", rep_nocons) == (0, 0, 3)

    # 4. 이미 SENT 상태 보고서 -> 400 INVALID_STATE
    rid_sent = _make_recipient(owner, org="O1")
    rep_sent, _ = _make_report(owner, recipient_id=rid_sent, status="SENT", version=5)
    res_sent = client.post(
        f"/api/v1/orgs/O1/reports/{rep_sent}/send",
        headers=auth(client, "p1", key=True),
        json={"version": 5},
    )
    assert_error(res_sent, 400, "INVALID_STATE")
    assert _counts(owner, "O1", rep_sent) == (0, 0, 5)


def test_gate_resolve_port_errors_and_no_secret(owner):
    """C 포트 resolve()의 404/409/400 오류 코드와 비밀 미노출을 직접 검증한다."""
    scope_o1 = Scope(
        Actor(_account_id(owner, "r1@example.test"), "O1", "REQUESTER"), "O1", uuid4()
    )
    rid_o2 = _make_recipient(owner, org="O2", version=1)
    rid_ver2 = _make_recipient(owner, org="O1", version=2)
    rid_inactive = _make_recipient(owner, org="O1", active=False)
    rid_noconsent = _make_recipient(owner, org="O1", consent_at=None)
    rid_revoked = _make_recipient(
        owner, org="O1", revoked_at=datetime(2025, 3, 2, 16, 0, tzinfo=UTC)
    )

    with pytest.raises(DomainError) as exc_nf:
        resolve(scope_o1, rid_o2, 1)
    assert (exc_nf.value.status, exc_nf.value.code) == (404, "NOT_FOUND")

    with pytest.raises(DomainError) as exc_ch:
        resolve(scope_o1, rid_ver2, 1)
    assert (exc_ch.value.status, exc_ch.value.code) == (409, "RECIPIENT_CHANGED")

    for bad_rid in (rid_inactive, rid_noconsent, rid_revoked):
        with pytest.raises(DomainError) as exc_un:
            resolve(scope_o1, bad_rid, 1)
        assert (exc_un.value.status, exc_un.value.code) == (
            400,
            "RECIPIENT_UNAVAILABLE",
        )

    ok = resolve(scope_o1, str(rid_ver2), 2)
    assert set(ok) == {"id", "version", "userId", "channel", "maskedLabel", "available"}
    assert ok["available"] is True
    assert "secret-gate" not in json.dumps(ok)


def test_gate_send_auth_cross_org_key_reuse_and_expiry(client, owner, monkeypatch):
    """무인증 401, 타 기관 404, 잘못된 입력 422, 다른 경로 같은 키 409, 만료 후 유일성 유지."""
    fixed = clock.FixedClock(datetime(2025, 3, 2, 18, 0, tzinfo=UTC))
    monkeypatch.setattr(clock, "CLOCK", fixed)

    rid = _make_recipient(owner, org="O1")
    rep1, _ = _make_report(owner, recipient_id=rid, status="APPROVED", version=3)
    rep2, _ = _make_report(owner, recipient_id=rid, status="APPROVED", version=3)

    # 무인증 401
    res_noauth = client.post(
        f"/api/v1/orgs/O1/reports/{rep1}/send",
        headers={"Idempotency-Key": str(uuid4())},
        json={"version": 3},
    )
    assert_error(res_noauth, 401, "INVALID_TOKEN")

    # 타 기관 p2가 O1 경로 및 O2 경로로 O1 리포트 발송 -> 404
    for org_path in ("O1", "O2"):
        res_xorg = client.post(
            f"/api/v1/orgs/{org_path}/reports/{rep1}/send",
            headers=auth(client, "p2", key=True),
            json={"version": 3},
        )
        assert_error(res_xorg, 404, "NOT_FOUND")
    assert _counts(owner, "O1", rep1) == (0, 0, 3)

    # Idempotency-Key 누락, extra 필드, version=0 -> 422
    res_nokey = client.post(
        f"/api/v1/orgs/O1/reports/{rep1}/send",
        headers=auth(client, "p1", key=False),
        json={"version": 3},
    )
    assert_error(res_nokey, 422, "INVALID_INPUT", "idempotency-key")

    res_extra = client.post(
        f"/api/v1/orgs/O1/reports/{rep1}/send",
        headers=auth(client, "p1", key=True),
        json={"version": 3, "extra": 1},
    )
    assert_error(res_extra, 422, "INVALID_INPUT", "extra")

    res_zero = client.post(
        f"/api/v1/orgs/O1/reports/{rep1}/send",
        headers=auth(client, "p1", key=True),
        json={"version": 0},
    )
    assert_error(res_zero, 422, "INVALID_INPUT", "version")

    # 정상 접수 후 같은 키로 다른 reportId 요청 -> 409 KEY_REUSED
    hdr = auth(client, "p1", key=True)
    ok = client.post(
        f"/api/v1/orgs/O1/reports/{rep1}/send", headers=hdr, json={"version": 3}
    )
    assert ok.status_code == 202
    reused_other = client.post(
        f"/api/v1/orgs/O1/reports/{rep2}/send", headers=hdr, json={"version": 3}
    )
    assert_error(reused_other, 409, "KEY_REUSED")
    assert _counts(owner, "O1", rep2) == (0, 0, 3)

    # 24시간 만료 후 같은 키 재시도: 발송 유일 제약 유지 (v3은 409 VERSION_CONFLICT, v4는 409 DELIVERY_EXISTS)
    fixed.advance(hours=24, seconds=1)
    # 토큰도 만료되었으므로 새 토큰에 같은 Idempotency-Key 사용
    expired_hdr = auth(client, "p1", key=False) | {
        "Idempotency-Key": hdr["Idempotency-Key"]
    }
    res_after_v3 = client.post(
        f"/api/v1/orgs/O1/reports/{rep1}/send", headers=expired_hdr, json={"version": 3}
    )
    assert_error(res_after_v3, 409, "VERSION_CONFLICT")
    res_after_v4 = client.post(
        f"/api/v1/orgs/O1/reports/{rep1}/send", headers=expired_hdr, json={"version": 4}
    )
    assert_error(res_after_v4, 409, "DELIVERY_EXISTS")
    assert _counts(owner, "O1", rep1) == (1, 1, 4)


def test_gate_delivery_attempts_and_admin_pagination(client, owner):
    """delivery_attempts 정렬·필드·provider_ref 미노출, ADMIN 조회, recipients 전체 페이지네이션."""
    rid = _make_recipient(owner, org="O1")
    rep, _ = _make_report(owner, recipient_id=rid, status="APPROVED", version=3)
    queued = client.post(
        f"/api/v1/orgs/O1/reports/{rep}/send",
        headers=auth(client, "p1", key=True),
        json={"version": 3},
    )
    assert queued.status_code == 202
    delivery_id = UUID(queued.json()["deliveryId"])

    t1 = datetime(2025, 3, 2, 18, 1, tzinfo=UTC)
    t2 = datetime(2025, 3, 2, 18, 2, tzinfo=UTC)
    with owner.begin() as db:
        db.execute(
            text(
                """INSERT INTO delivery_attempts
                (org_id, delivery_id, attempt_no, started_at, ended_at, outcome, error_code, provider_ref)
                VALUES
                ('O1', :did, 2, :t2, :t2_end, 'ACCEPTED', NULL, 'attempt-secret-ref-2'),
                ('O1', :did, 1, :t1, :t1_end, 'FAILED', 'PROVIDER_REJECTED', 'attempt-secret-ref-1')"""
            ),
            {
                "did": delivery_id,
                "t1": t1,
                "t1_end": t1 + timedelta(seconds=2),
                "t2": t2,
                "t2_end": t2 + timedelta(seconds=1),
            },
        )
        db.execute(
            text(
                """UPDATE deliveries SET state='ACCEPTED', accepted_at=:acc, provider_ref='prov-ok-1'
                WHERE org_id='O1' AND id=:did"""
            ),
            {"did": delivery_id, "acc": t2 + timedelta(seconds=1)},
        )

    # ADMIN으로 O1 발송 결과 조회
    detail = client.get(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}", headers=auth(client, "admin")
    )
    assert detail.status_code == 200, detail.text
    assert_contract(detail, "delivery")
    assert "attempt-secret-ref" not in detail.text
    body = detail.json()
    assert body["state"] == "ACCEPTED"
    assert body["providerRef"] == "prov-ok-1"
    assert body["acceptedAt"].endswith("Z")
    assert [a["attemptNo"] for a in body["attempts"]] == [1, 2]
    assert body["attempts"][0]["outcome"] == "FAILED"
    assert body["attempts"][0]["errorCode"] == "PROVIDER_REJECTED"
    assert body["attempts"][1]["outcome"] == "ACCEPTED"

    # ADMIN으로 없는 기관 조회 -> 404
    res_nf = client.get(
        "/api/v1/orgs/NO_SUCH_ORG/recipients", headers=auth(client, "admin")
    )
    assert_error(res_nf, 404, "NOT_FOUND")

    # recipients 페이지네이션 전체 순회(limit=2): 중복·누락 0, 정렬 유지
    seen: list[str] = []
    cur = None
    for _ in range(50):
        params = {"limit": 2} | ({"cursor": cur} if cur else {})
        r = client.get(
            "/api/v1/orgs/O1/recipients", headers=auth(client, "admin"), params=params
        )
        assert r.status_code == 200
        assert_contract(r, "recipients")
        data = r.json()
        seen.extend(item["id"] for item in data["items"])
        cur = data["nextCursor"]
        if cur is None:
            break
    assert cur is None
    assert len(seen) == len(set(seen))
    assert seen == sorted(seen)
