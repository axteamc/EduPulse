"""C1.2 전송 워커와 장애 격리 시험 (T1~T3, G1~G3).

실발송 없이 실제 PostgreSQL 16과 로컬 모의 수신기(tests/delivery/sinks)로 검증한다.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import json
import logging
import threading
from uuid import UUID, uuid4

import pytest
from app import clock
from core.ports import approval_digest
from fastapi.testclient import TestClient
from main import app
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from tests.delivery.sinks import MockSink, SinkAdapter
from tests.support.http import auth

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


@pytest.fixture
def fixed_clock(monkeypatch: pytest.MonkeyPatch):
    fc = clock.FixedClock(datetime(2025, 3, 3, 0, 0, tzinfo=UTC))
    monkeypatch.setattr(clock, "CLOCK", fc)
    return fc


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
    user_id: str | None = None,
    channel: str = "EMAIL",
    masked_label: str = "org-mail@***",
    secret_ref: str | None = None,
    version: int = 1,
    active: bool = True,
    consent_at: datetime | None = datetime(2025, 3, 2, 15, 0, tzinfo=UTC),
    revoked_at: datetime | None = None,
) -> tuple[UUID, str]:
    rid = uuid4()
    secret = secret_ref or f"secret/{org}/{rid}/target-raw@example.test"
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
                "secret": secret,
                "version": version,
                "active": active,
                "consent_at": consent_at,
                "revoked_at": revoked_at,
            },
        )
    return rid, secret


def _make_approved_report(
    owner,
    *,
    org: str = "O1",
    recipient_id: UUID,
    recipient_version: int = 1,
    channel: str = "EMAIL",
    body: str = "승인된 주간 코칭 본문입니다.",
    renderer_version: str | None = "v1",
    extra_facts: dict[str, object] | None = None,
) -> tuple[UUID, UUID, str]:
    author_id = _account_id(
        owner, "r1@example.test" if org == "O1" else "r2@example.test"
    )
    approver_id = _account_id(
        owner, "p1@example.test" if org == "O1" else "p2@example.test"
    )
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
    if extra_facts:
        facts.update(extra_facts)

    digest = approval_digest(
        {
            "body": body,
            "facts": facts,
            "channel": channel,
            "recipientId": str(recipient_id),
            "recipientVersion": recipient_version,
            "rendererVersion": renderer_version or "v1",
        }
    )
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
                        :recipient_id, :recipient_version, 'APPROVED', 3, :body,
                        :approved_by, :approved_at, :approval_hash, NULL, NULL)"""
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
                "body": body,
                "approved_by": approver_id,
                "approved_at": datetime(2025, 3, 2, 16, 0, tzinfo=UTC),
                "approval_hash": digest,
            },
        )
    return gen_id, rep_id, digest


def _queue_via_api(
    client: TestClient,
    report_id: UUID,
    *,
    org: str = "O1",
    actor: str = "p1",
    idem_key: str | None = None,
) -> tuple[UUID, str]:
    key = idem_key or str(uuid4())
    headers = {**auth(client, actor), "Idempotency-Key": key}
    resp = client.post(
        f"/api/v1/orgs/{org}/reports/{report_id}/send",
        headers=headers,
        json={"version": 3},
    )
    assert resp.status_code == 202, resp.text
    return UUID(resp.json()["deliveryId"]), key


def _delivery_row(owner, org: str, delivery_id: UUID):
    with owner.connect() as db:
        return (
            db.execute(
                text("SELECT * FROM deliveries WHERE org_id=:org AND id=:id"),
                {"org": org, "id": delivery_id},
            )
            .mappings()
            .one()
        )


def _attempt_rows(owner, org: str, delivery_id: UUID):
    with owner.connect() as db:
        return (
            db.execute(
                text(
                    "SELECT * FROM delivery_attempts WHERE org_id=:org AND delivery_id=:id "
                    "ORDER BY attempt_no ASC"
                ),
                {"org": org, "id": delivery_id},
            )
            .mappings()
            .all()
        )


def _report_row(owner, org: str, report_id: UUID):
    with owner.connect() as db:
        return (
            db.execute(
                text("SELECT * FROM reports WHERE org_id=:org AND id=:id"),
                {"org": org, "id": report_id},
            )
            .mappings()
            .one()
        )


def _audit_rows(owner, org: str, report_id: UUID):
    with owner.connect() as db:
        return (
            db.execute(
                text(
                    "SELECT * FROM report_audit_logs WHERE org_id=:org AND report_id=:id "
                    "ORDER BY version ASC"
                ),
                {"org": org, "id": report_id},
            )
            .mappings()
            .all()
        )


def test_t1_worker_competition_and_burst_single_accept(
    owner, client: TestClient, fixed_clock
):
    """C1.2-T1: 두 워커 경쟁과 연타에 모의 접수 1건."""
    from modules.delivery.worker import claim, dispatch, run_pending

    rid, _ = _make_recipient(owner, channel="EMAIL", masked_label="t1@***")
    _, rep_id, _ = _make_approved_report(owner, recipient_id=rid, channel="EMAIL")

    # P 연타(동일 멱등 키 5회)로 1건만 QUEUED
    idem_key = str(uuid4())
    delivery_ids = set()
    for _ in range(5):
        did, _ = _queue_via_api(client, rep_id, idem_key=idem_key)
        delivery_ids.add(did)
    assert len(delivery_ids) == 1
    delivery_id = next(iter(delivery_ids))

    email_sink = MockSink("EMAIL")
    adapters = {
        "EMAIL": SinkAdapter(email_sink),
        "SLACK": SinkAdapter(MockSink("SLACK")),
    }

    # 두 워커 스레드가 동시에 선점 경쟁
    barrier = threading.Barrier(2)

    def compete():
        barrier.wait()
        attempt = claim(fixed_clock.now())
        if attempt is None:
            return None
        return dispatch(attempt, adapters=adapters, now=fixed_clock.now())

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: compete(), range(2)))

    claimed = [r for r in results if r is not None]
    assert len(claimed) == 1
    assert claimed[0].state == "ACCEPTED"
    assert claimed[0].applied is True
    assert email_sink.count == 1

    # 추가 워커 실행에도 추가 접수 0건
    assert run_pending(fixed_clock.now(), adapters=adapters) == 0
    assert email_sink.count == 1

    d_row = _delivery_row(owner, "O1", delivery_id)
    assert d_row["state"] == "ACCEPTED"
    assert d_row["accepted_at"] == fixed_clock.now()
    assert d_row["provider_ref"] == email_sink.records[0].provider_ref
    assert d_row["lease_until"] is None
    assert d_row["error_code"] is None

    attempts = _attempt_rows(owner, "O1", delivery_id)
    assert len(attempts) == 1
    assert attempts[0]["attempt_no"] == 1
    assert attempts[0]["outcome"] == "ACCEPTED"
    assert attempts[0]["provider_ref"] == email_sink.records[0].provider_ref

    rep = _report_row(owner, "O1", rep_id)
    assert rep["status"] == "SENT"
    assert rep["version"] == 5
    assert rep["sent_at"] == fixed_clock.now()

    audits = _audit_rows(owner, "O1", rep_id)
    assert [a["action"] for a in audits] == ["QUEUE", "ACCEPTED"]
    assert audits[-1]["actor_id"] is None
    assert str(audits[-1]["request_id"]) == idem_key

    # GET /deliveries/{id} 관측 검증
    resp = client.get(
        f"/api/v1/orgs/O1/deliveries/{delivery_id}",
        headers=auth(client, "p1"),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["state"] == "ACCEPTED"
    assert body["providerRef"] == email_sink.records[0].provider_ref
    assert len(body["attempts"]) == 1
    assert body["attempts"][0]["outcome"] == "ACCEPTED"


def test_t2_crash_after_accept_and_late_response_no_extra_accept(
    owner, client: TestClient, fixed_clock
):
    """C1.2-T2: 접수 직후 강제 중단과 늦은 응답에도 추가 접수 0."""
    from modules.delivery.worker import claim, dispatch, expire_leases, run_pending

    # 1) 접수 직후 강제 중단 시뮬레이션
    rid1, _ = _make_recipient(owner, channel="EMAIL", masked_label="t2a@***")
    _, rep_id1, _ = _make_approved_report(owner, recipient_id=rid1, channel="EMAIL")
    delivery_id1, idem_key1 = _queue_via_api(client, rep_id1)

    sink1 = MockSink("EMAIL")

    class SimulatedCrash(BaseException):
        pass

    def crash_after_accept(_ref: str) -> None:
        raise SimulatedCrash("worker killed right after external accept")

    crash_adapters = {
        "EMAIL": SinkAdapter(sink1, on_after_accept=crash_after_accept),
        "SLACK": SinkAdapter(MockSink("SLACK")),
    }
    attempt1 = claim(fixed_clock.now())
    assert attempt1 is not None
    assert attempt1.delivery_id == delivery_id1
    assert _report_row(owner, "O1", rep_id1)["version"] == 4

    with pytest.raises(SimulatedCrash):
        dispatch(attempt1, adapters=crash_adapters, now=fixed_clock.now())

    # 외부 접수는 1건 됐고 DB는 SENDING에 머물러 있다
    assert sink1.count == 1
    assert _delivery_row(owner, "O1", delivery_id1)["state"] == "SENDING"

    # 61초 경과 후 복구 → UNKNOWN, 자동 재전송 0
    fixed_clock.advance(seconds=61)
    assert expire_leases(fixed_clock.now()) == 1
    assert _delivery_row(owner, "O1", delivery_id1)["state"] == "UNKNOWN"
    assert _delivery_row(owner, "O1", delivery_id1)["error_code"] == "LEASE_EXPIRED"
    assert _report_row(owner, "O1", rep_id1)["status"] == "APPROVED"
    assert _report_row(owner, "O1", rep_id1)["version"] == 5

    # 워커를 다시 여러 번 돌려도 UNKNOWN은 자동 재전송하지 않는다
    healthy_adapters = {
        "EMAIL": SinkAdapter(sink1),
        "SLACK": SinkAdapter(MockSink("SLACK")),
    }
    assert run_pending(fixed_clock.now(), adapters=healthy_adapters) == 0
    assert sink1.count == 1

    audits1 = _audit_rows(owner, "O1", rep_id1)
    assert [a["action"] for a in audits1] == ["QUEUE", "UNKNOWN"]
    assert str(audits1[-1]["request_id"]) == idem_key1

    # 2) 늦은 응답 도착 시에도 추가 접수 0 및 상태 보존
    rid2, _ = _make_recipient(owner, channel="EMAIL", masked_label="t2b@***")
    _, rep_id2, _ = _make_approved_report(owner, recipient_id=rid2, channel="EMAIL")
    delivery_id2, _ = _queue_via_api(client, rep_id2)

    sink2 = MockSink("EMAIL")
    entered = threading.Event()
    release = threading.Event()

    def slow_send(_wire: dict[str, object]) -> None:
        entered.set()
        release.wait(timeout=5.0)

    slow_adapters = {
        "EMAIL": SinkAdapter(sink2, on_before_send=slow_send),
        "SLACK": SinkAdapter(MockSink("SLACK")),
    }
    attempt2 = claim(fixed_clock.now())
    assert attempt2 is not None
    assert attempt2.delivery_id == delivery_id2

    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(dispatch, attempt2, adapters=slow_adapters)
        assert entered.wait(timeout=5.0)
        fixed_clock.advance(seconds=61)
        assert expire_leases(fixed_clock.now()) == 1
        release.set()
        late_outcome = fut.result(timeout=5.0)

    assert late_outcome.applied is False
    assert _delivery_row(owner, "O1", delivery_id2)["state"] == "UNKNOWN"
    assert _report_row(owner, "O1", rep_id2)["status"] == "APPROVED"
    assert sink2.count == 1
    assert run_pending(fixed_clock.now(), adapters=healthy_adapters) == 0
    assert sink2.count == 1


def test_t3_revoked_digest_mismatch_zero_external_and_personal_slack_blocked(
    owner, client: TestClient, fixed_clock, caplog: pytest.LogCaptureFixture
):
    """C1.2-T3: 철회·지문 불일치 외부 호출 0, 개인 Slack 차단."""
    from modules.delivery.worker import claim, dispatch, validate_recipient_channel

    email_sink = MockSink("EMAIL")
    slack_sink = MockSink("SLACK")
    adapters = {"EMAIL": SinkAdapter(email_sink), "SLACK": SinkAdapter(slack_sink)}

    # 1) 큐 등록 후 수신 철회 → 외부 호출 0, FAILED(RECIPIENT_UNAVAILABLE), 비밀 로그 0
    rid_revoked, secret_revoked = _make_recipient(
        owner, channel="EMAIL", masked_label="t3-rev@***"
    )
    _, rep_revoked, _ = _make_approved_report(
        owner, recipient_id=rid_revoked, channel="EMAIL"
    )
    did_revoked, _ = _queue_via_api(client, rep_revoked)

    with owner.begin() as db:
        db.execute(
            text("UPDATE recipients SET revoked_at=:now WHERE org_id='O1' AND id=:id"),
            {"now": fixed_clock.now(), "id": rid_revoked},
        )

    caplog.set_level(logging.DEBUG)
    attempt_rev = claim(fixed_clock.now())
    assert attempt_rev is not None
    assert attempt_rev.delivery_id == did_revoked
    out_rev = dispatch(attempt_rev, adapters=adapters, now=fixed_clock.now())

    assert out_rev.state == "FAILED"
    assert out_rev.error_code == "RECIPIENT_UNAVAILABLE"
    assert out_rev.applied is True
    assert email_sink.count == 0
    assert slack_sink.count == 0
    assert _delivery_row(owner, "O1", did_revoked)["state"] == "FAILED"
    assert (
        _delivery_row(owner, "O1", did_revoked)["error_code"] == "RECIPIENT_UNAVAILABLE"
    )
    assert _report_row(owner, "O1", rep_revoked)["status"] == "APPROVED"
    assert _report_row(owner, "O1", rep_revoked)["version"] == 5
    assert [a["action"] for a in _audit_rows(owner, "O1", rep_revoked)] == [
        "QUEUE",
        "FAILED",
    ]
    assert secret_revoked not in caplog.text

    # 2) 승인 지문 불일치(본문 변조) → 외부 호출 0, FAILED(APPROVAL_MISMATCH)
    rid_hash, secret_hash = _make_recipient(
        owner, channel="EMAIL", masked_label="t3-hash@***"
    )
    _, rep_hash, _ = _make_approved_report(
        owner, recipient_id=rid_hash, channel="EMAIL", body="원본 승인 본문"
    )
    did_hash, _ = _queue_via_api(client, rep_hash)

    with owner.begin() as db:
        db.execute(
            text("UPDATE reports SET body='변조된 본문' WHERE org_id='O1' AND id=:id"),
            {"id": rep_hash},
        )

    attempt_hash = claim(fixed_clock.now())
    assert attempt_hash is not None
    assert attempt_hash.delivery_id == did_hash
    out_hash = dispatch(attempt_hash, adapters=adapters, now=fixed_clock.now())

    assert out_hash.state == "FAILED"
    assert out_hash.error_code == "APPROVAL_MISMATCH"
    assert email_sink.count == 0
    assert slack_sink.count == 0
    assert _delivery_row(owner, "O1", did_hash)["state"] == "FAILED"
    assert _delivery_row(owner, "O1", did_hash)["error_code"] == "APPROVAL_MISMATCH"
    assert _report_row(owner, "O1", rep_hash)["status"] == "APPROVED"
    assert [a["action"] for a in _audit_rows(owner, "O1", rep_hash)] == [
        "QUEUE",
        "FAILED",
    ]
    assert secret_hash not in caplog.text
    assert "변조된 본문" not in caplog.text

    # 3) 개인 Slack 차단: DB CHECK + 서비스 계층 이중 차단
    with owner.begin() as db:
        with pytest.raises(IntegrityError):
            db.execute(
                text(
                    """INSERT INTO recipients
                    (org_id, id, user_id, channel, masked_label, secret_ref,
                     version, active, consent_at, revoked_at)
                    VALUES ('O1', :id, 'U1', 'SLACK', 'u1-slack', 'secret/u1-slack',
                            1, true, :now, NULL)"""
                ),
                {"id": uuid4(), "now": fixed_clock.now()},
            )
    assert validate_recipient_channel(user_id="U1", channel="SLACK") is False
    assert validate_recipient_channel(user_id="U1", channel="EMAIL") is True
    assert validate_recipient_channel(user_id=None, channel="SLACK") is True


def test_g1_worker_exit_right_after_external_accept_recovers_to_unknown(
    owner, client: TestClient, fixed_clock
):
    """C1.2-G1: 외부 접수 직후 worker를 종료하면 복구 후 UNKNOWN이다."""
    from modules.delivery.worker import claim, dispatch, expire_leases

    rid, _ = _make_recipient(owner, channel="EMAIL", masked_label="g1@***")
    _, rep_id, _ = _make_approved_report(owner, recipient_id=rid, channel="EMAIL")
    delivery_id, _ = _queue_via_api(client, rep_id)

    sink = MockSink("EMAIL")

    class WorkerExited(BaseException):
        pass

    def exit_after_accept(_ref: str) -> None:
        raise WorkerExited("abrupt exit")

    adapters = {
        "EMAIL": SinkAdapter(sink, on_after_accept=exit_after_accept),
        "SLACK": SinkAdapter(MockSink("SLACK")),
    }
    attempt = claim(fixed_clock.now())
    assert attempt is not None
    assert attempt.lease_until == fixed_clock.now() + timedelta(seconds=60)

    with pytest.raises(WorkerExited):
        dispatch(attempt, adapters=adapters, now=fixed_clock.now())

    assert sink.count == 1
    assert _delivery_row(owner, "O1", delivery_id)["state"] == "SENDING"

    # 59초 경과 시점에는 임대 유효 → 아직 만료되지 않음
    fixed_clock.advance(seconds=59)
    assert expire_leases(fixed_clock.now()) == 0
    assert _delivery_row(owner, "O1", delivery_id)["state"] == "SENDING"

    # 60초 정각 경과 시 복구 → UNKNOWN
    fixed_clock.advance(seconds=1)
    assert expire_leases(fixed_clock.now()) == 1

    d_row = _delivery_row(owner, "O1", delivery_id)
    assert d_row["state"] == "UNKNOWN"
    assert d_row["error_code"] == "LEASE_EXPIRED"
    assert d_row["lease_until"] is None
    assert d_row["accepted_at"] is None

    attempts = _attempt_rows(owner, "O1", delivery_id)
    assert len(attempts) == 1
    assert attempts[0]["outcome"] == "UNKNOWN"
    assert attempts[0]["error_code"] == "LEASE_EXPIRED"
    assert attempts[0]["ended_at"] == fixed_clock.now()

    rep = _report_row(owner, "O1", rep_id)
    assert rep["status"] == "APPROVED"
    assert rep["sent_at"] is None
    assert rep["version"] == 5
    assert sink.count == 1


def test_g2_late_success_after_lease_expiry_does_not_overwrite_reconciliation(
    owner, client: TestClient, fixed_clock
):
    """C1.2-G2: 임대 만료 뒤 늦게 도착한 성공이 대사 결과를 덮지 않는다."""
    from modules.delivery.worker import claim, dispatch, expire_leases

    rid, _ = _make_recipient(owner, channel="EMAIL", masked_label="g2@***")
    _, rep_id, _ = _make_approved_report(owner, recipient_id=rid, channel="EMAIL")
    delivery_id, _ = _queue_via_api(client, rep_id)

    sink = MockSink("EMAIL")
    entered = threading.Event()
    release = threading.Event()

    def hold_response(_wire: dict[str, object]) -> None:
        entered.set()
        release.wait(timeout=5.0)

    adapters = {
        "EMAIL": SinkAdapter(sink, on_before_send=hold_response),
        "SLACK": SinkAdapter(MockSink("SLACK")),
    }
    attempt = claim(fixed_clock.now())
    assert attempt is not None

    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(dispatch, attempt, adapters=adapters)
        assert entered.wait(timeout=5.0)

        # 임대 만료 → 복구(UNKNOWN)
        fixed_clock.advance(seconds=61)
        assert expire_leases(fixed_clock.now()) == 1
        assert _delivery_row(owner, "O1", delivery_id)["state"] == "UNKNOWN"

        # 관리자 M의 대사 결과 반영(C2.1 전이므로 DB에서 대사 완료 상태 기록)
        reconcile_ref = "reconciled-provider-ref-42"
        reconcile_at = fixed_clock.now()
        with owner.begin() as db:
            db.execute(
                text(
                    """UPDATE deliveries
                    SET state='ACCEPTED', accepted_at=:at, provider_ref=:ref, error_code=NULL
                    WHERE org_id='O1' AND id=:id"""
                ),
                {"at": reconcile_at, "ref": reconcile_ref, "id": delivery_id},
            )
            db.execute(
                text(
                    """UPDATE reports
                    SET status='SENT', sent_at=:at, version=version+1, updated_at=:at
                    WHERE org_id='O1' AND id=:id"""
                ),
                {"at": reconcile_at, "id": rep_id},
            )
        version_after_reconcile = _report_row(owner, "O1", rep_id)["version"]
        audits_before_late = len(_audit_rows(owner, "O1", rep_id))

        # 늦은 성공 응답을 풀어 반영 시도
        release.set()
        outcome = fut.result(timeout=5.0)

    assert outcome.applied is False
    d_row = _delivery_row(owner, "O1", delivery_id)
    assert d_row["state"] == "ACCEPTED"
    assert d_row["provider_ref"] == reconcile_ref
    assert d_row["accepted_at"] == reconcile_at
    assert _report_row(owner, "O1", rep_id)["version"] == version_after_reconcile
    assert len(_audit_rows(owner, "O1", rep_id)) == audits_before_late
    # 원본 시도의 UNKNOWN 이력도 덮이지 않고 보존된다
    attempts = _attempt_rows(owner, "O1", delivery_id)
    assert attempts[0]["outcome"] == "UNKNOWN"


def test_g3_email_and_slack_only_send_approved_body_and_target(
    owner, client: TestClient, fixed_clock, caplog: pytest.LogCaptureFixture
):
    """C1.2-G3: 이메일과 Slack 모두 승인된 본문·대상 이외에는 전송하지 않는다."""
    from modules.delivery.worker import run_pending

    canary_fact = "CANARY_FACT_DO_NOT_SEND_9981"
    other_secret = "secret/O1/other-recipient-do-not-send@example.test"
    _make_recipient(
        owner, channel="EMAIL", masked_label="other@***", secret_ref=other_secret
    )

    # 1) 기관 EMAIL, 2) 개인 EMAIL, 3) 기관 SLACK
    rid_org_email, sec_org_email = _make_recipient(
        owner, channel="EMAIL", user_id=None, masked_label="org-mail@***"
    )
    rid_user_email, sec_user_email = _make_recipient(
        owner, channel="EMAIL", user_id="U1", masked_label="u1@***"
    )
    rid_slack, sec_slack = _make_recipient(
        owner, channel="SLACK", user_id=None, masked_label="#edu-alerts"
    )

    body_org_email = "기관 이메일 승인 본문 A"
    body_user_email = "개인 이메일 승인 본문 B"
    body_slack = "기관 슬랙 승인 본문 C"

    _, rep_oe, hash_oe = _make_approved_report(
        owner,
        recipient_id=rid_org_email,
        channel="EMAIL",
        body=body_org_email,
        extra_facts={"internalNote": canary_fact},
    )
    _, rep_ue, hash_ue = _make_approved_report(
        owner,
        recipient_id=rid_user_email,
        channel="EMAIL",
        body=body_user_email,
        extra_facts={"internalNote": canary_fact},
    )
    _, rep_sl, hash_sl = _make_approved_report(
        owner,
        recipient_id=rid_slack,
        channel="SLACK",
        body=body_slack,
        extra_facts={"internalNote": canary_fact},
    )

    did_oe, _ = _queue_via_api(client, rep_oe)
    did_ue, _ = _queue_via_api(client, rep_ue)
    did_sl, _ = _queue_via_api(client, rep_sl)

    email_sink = MockSink("EMAIL")
    slack_sink = MockSink("SLACK")
    adapters = {"EMAIL": SinkAdapter(email_sink), "SLACK": SinkAdapter(slack_sink)}

    caplog.set_level(logging.DEBUG)
    processed = run_pending(fixed_clock.now(), adapters=adapters)
    assert processed == 3
    assert email_sink.count == 2
    assert slack_sink.count == 1

    allowed_keys = {"deliveryId", "channel", "targetRef", "body", "approvalHash"}
    expected_by_did = {
        str(did_oe): ("EMAIL", sec_org_email, body_org_email, hash_oe),
        str(did_ue): ("EMAIL", sec_user_email, body_user_email, hash_ue),
        str(did_sl): ("SLACK", sec_slack, body_slack, hash_sl),
    }

    for rec in email_sink.records + slack_sink.records:
        assert set(rec.wire.keys()) == allowed_keys
        did_str = str(rec.wire["deliveryId"])
        exp_channel, exp_target, exp_body, exp_hash = expected_by_did[did_str]
        assert rec.wire["channel"] == exp_channel
        assert rec.wire["targetRef"] == exp_target
        assert rec.wire["body"] == exp_body
        assert rec.wire["approvalHash"] == exp_hash
        serialized = json.dumps(rec.wire, ensure_ascii=False)
        assert canary_fact not in serialized
        assert other_secret not in serialized
        assert "U1" not in serialized

    # 로그에 비밀 참조·본문 원문 노출 0건
    for secret in (sec_org_email, sec_user_email, sec_slack, other_secret):
        assert secret not in caplog.text
    for body_text in (body_org_email, body_user_email, body_slack):
        assert body_text not in caplog.text
