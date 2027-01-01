"""CQ1 전송 장애 시점별 시험. 기대값은 제품 코드를 거치지 않고 여기서 만든다."""

import signal
from datetime import UTC, datetime, timedelta

import pytest

from tests.support.state import BODY, sha
from tests.hardening.c.faults import receiver
from tests.hardening.c.faults.support import ROUNDS, run_flow
from tests.support.http import assert_contract, assert_error

T0 = datetime(2025, 3, 2, 15, tzinfo=UTC)
LEASE_END = T0 + timedelta(seconds=60)
DAY = T0 + timedelta(days=1)
DAY_LEASE_END = DAY + timedelta(seconds=60)
LAST = DAY + timedelta(hours=1)

UNRECEIVED = ("claimed", "before_receipt")
RECEIVED = ("after_receipt", "saving")
STAGES = (*UNRECEIVED, *RECEIVED, "done")


@pytest.fixture(scope="module", params=STAGES)
def flow(request):
    return run_flow(request.param)


# 독립 기대표 -----------------------------------------------------------------


def audit(version, action, actor, at, after="APPROVED", reason=None):
    return dict(
        version=version,
        action=action,
        actor=actor,
        before="APPROVED",
        after=after,
        reason=reason,
        at=at,
    )


def attempt(number, started, ended=None, outcome="SENDING", code=None, ref=None):
    return dict(
        attempt_no=number,
        started_at=started,
        ended_at=ended,
        outcome=outcome,
        error_code=code,
        provider_ref=ref,
    )


def refs(view):
    return [row["ref"] for row in view.receipts]


def final_history(flow, index):
    """마지막 관찰에서 있어야 할 시도와 큐 등록 이후 감사 전체."""
    work, view = flow.works[index], flow.last[index]
    p, m = work.accounts["P"], work.accounts["M"]
    (ref,) = refs(view)
    queued = audit(5, "QUEUE", p, T0)
    if flow.stage == "done":
        return [attempt(1, T0, T0, "ACCEPTED", ref=ref)], [
            queued,
            audit(6, "ACCEPTED", None, T0, "SENT"),
        ]
    attempts = [attempt(1, T0, LEASE_END, "UNKNOWN", "LEASE_EXPIRED")]
    audits = [queued, audit(6, "UNKNOWN", None, LEASE_END, reason="LEASE_EXPIRED")]
    if flow.stage in RECEIVED:
        audits.append(audit(7, "RECONCILE", m, DAY, "SENT", ref))
        return attempts, audits
    audits.append(audit(7, "RECONCILE", m, DAY, reason=work.evidence[0]))
    if index:
        audits += [
            audit(8, "RETRY", p, LAST),
            audit(9, "ACCEPTED", None, LAST, "SENT"),
        ]
        attempts.append(attempt(2, LAST, LAST, "ACCEPTED", ref=ref))
        return attempts, audits
    audits += [
        audit(8, "RETRY", p, DAY),
        audit(9, "UNKNOWN", None, DAY_LEASE_END, reason="LEASE_EXPIRED"),
        audit(10, "RECONCILE", m, LAST, reason=work.evidence[1]),
        audit(11, "RETRY", p, LAST),
        audit(12, "ACCEPTED", None, LAST, "SENT"),
    ]
    attempts += [
        attempt(2, DAY, DAY_LEASE_END, "UNKNOWN", "LEASE_EXPIRED"),
        attempt(3, LAST, LAST, "ACCEPTED", ref=ref),
    ]
    return attempts, audits


# 관찰값 읽기 ------------------------------------------------------------------


def attempts_of(work, view):
    rows = [r for r in view.db["attempts"].values() if r["delivery_id"] == work.id]
    names = attempt(0, None).keys()
    return [
        {name: row[name] for name in names}
        for row in sorted(rows, key=lambda r: r["attempt_no"])
    ]


def audits_of(work, view):
    rows = [r for r in view.db["audit"].values() if r["report_id"] == work.report]
    assert all(r["body_hash"] == sha(BODY) for r in rows if r["version"] > 1)
    return [
        dict(
            version=r["version"],
            action=r["action"],
            actor=r["actor_id"],
            before=r["before_status"],
            after=r["after_status"],
            reason=r["reason"],
            at=r["recorded_at"],
        )
        for r in sorted(rows, key=lambda r: r["version"])
        if r["version"] > 4
    ]


def check_state(work, view, state, version, *, code=None, lease=None, at, ref=None):
    """발송 행과 리포트 행의 모든 열을 큐 등록 직전 값에서 만든 기대 행과 대조한다."""
    original = work.seeded["reports"][work.report,]
    accepted = state == "ACCEPTED"
    assert view.db["deliveries"] == {
        (work.id,): dict(
            org_id=work.org,
            id=work.id,
            report_id=work.report,
            requested_by=work.accounts["P"],
            approval_hash=original["approval_hash"],
            state=state,
            created_at=T0,
            lease_until=lease,
            accepted_at=at if accepted else None,
            provider_ref=ref,
            error_code=code,
        )
    }
    changed = dict(version=version, updated_at=at)
    if accepted:
        changed |= dict(status="SENT", sent_at=at)
    assert view.db["reports"][work.report,] == original | changed


def check_sending(work, view, number=1, started=T0, version=5):
    lease = started + timedelta(seconds=60)
    check_state(work, view, "SENDING", version, lease=lease, at=started)
    assert attempts_of(work, view)[-1] == attempt(number, started)
    assert len(attempts_of(work, view)) == number
    assert audits_of(work, view)[-1]["version"] == version


def check_killed(stop, work, point):
    """자식이 바로 그 지점에서 멈췄고 SIGKILL로 끝났으며 연결까지 사라졌다."""
    assert stop.reached == (point, str(work.id)), stop.stderr
    assert stop.returncode == -signal.SIGKILL
    assert stop.connections[0] > 0
    assert stop.connections[1] == 0
    assert "worker job error" not in stop.stderr


# G1 --------------------------------------------------------------------------


def test_g1_process_killed_at_each_point(flow):
    assert len(flow.stops) == len(flow.works) == ROUNDS == 3
    assert len({work.org for work in flow.works}) == ROUNDS
    for work, stop in zip(flow.works, flow.stops, strict=True):
        check_killed(stop, work, flow.stage)
        # 외부 호출 중에는 잠금이 없고, 결과 저장 중에만 리포트 행이 잠겨 있다.
        assert stop.locked == (flow.stage == "saving", False)
        for view in (stop.paused, stop.after):
            received = 0 if flow.stage in UNRECEIVED else 1
            assert len(view.receipts) == received
            if flow.stage != "done":
                check_sending(work, view)
                continue
            (ref,) = refs(view)
            check_state(work, view, "ACCEPTED", 6, at=T0, ref=ref)
            assert (attempts_of(work, view), audits_of(work, view)) == final_history(
                flow, flow.works.index(work)
            )
        assert stop.paused == stop.after


def test_g1_second_attempt_killed_at_same_point(flow):
    if flow.stage not in UNRECEIVED:
        assert flow.second_stop is None
        return
    stop, work = flow.second_stop, flow.works[0]
    check_killed(stop, work, flow.stage)
    for view in (stop.paused, stop.after):
        assert view.receipts == []
        check_sending(work, view, number=2, started=DAY, version=8)


def test_g1_killed_while_saving_lease_expiry(flow):
    if flow.stage != "after_receipt":
        assert flow.expiry_stop is None
        return
    stop = flow.expiry_stop
    (work,) = [w for w in flow.works if str(w.id) == stop.reached[1]]
    check_killed(stop, work, "expiring")
    assert stop.locked == (True, False)
    # 저장 중에도, 끊긴 뒤에도 세 건 모두 만료 전 상태 그대로다.
    assert flow.views["after_expiry_kill"] == flow.views["59s"]
    assert stop.paused == stop.after == flow.views["59s"][flow.works.index(work)]


# G2 --------------------------------------------------------------------------


def test_g2_receiver_counts_every_receipt(tmp_path):
    """수신기가 중복을 지우면 이중 접수를 놓친다. 같은 내용 두 번은 2건이다."""
    path = tmp_path / "receiver.db"
    receiver.create(path)
    wire = dict(deliveryId="d", channel="EMAIL", targetRef="t", approvalHash="h")
    first, second = receiver.accept(path, wire), receiver.accept(path, wire)
    receiver.accept(path, wire | dict(deliveryId="other"))
    assert first != second
    rows = receiver.receipts(path, "d")
    assert [row["ref"] for row in rows] == [first, second]
    assert receiver.total(path) == 3


def test_g2_receipts_match_deliveries(flow):
    assert flow.total_receipts == ROUNDS
    for work, view in zip(flow.works, flow.last, strict=True):
        approved = work.seeded["reports"][work.report,]["approval_hash"]
        (row,) = view.receipts
        assert row == dict(
            ref=row["ref"],
            deliveryId=str(work.id),
            channel="EMAIL",
            targetRef="secret://synthetic/b",
            approvalHash=approved,
        )
        assert view.db["deliveries"][work.id,]["provider_ref"] == row["ref"]


def test_g2_shared_database_untouched(flow):
    assert flow.shared_before == flow.shared_after
    assert flow.leftover_databases == []


# G3 --------------------------------------------------------------------------


def test_g3_restarts_finish_cleanly(flow):
    assert len(flow.restarts) >= 5
    for label, run in flow.restarts.items():
        assert (run.returncode, run.reached) == (0, None), (label, run.stderr)
        assert "worker job error" not in run.stderr, label


def test_g3_lease_boundary_and_no_automatic_resend(flow):
    """59초에는 그대로, 60초에 한 번만 UNKNOWN, 그 뒤 재기동은 아무것도 바꾸지 않는다."""
    for index, work in enumerate(flow.works):
        early, expired, hour, day = (
            flow.views[label][index] for label in ("59s", "60s", "1h", "1d")
        )
        assert early == flow.stops[index].after
        assert expired == hour == day
        assert expired.receipts == early.receipts
        if flow.stage == "done":
            assert expired == early
            continue
        check_state(work, expired, "UNKNOWN", 6, code="LEASE_EXPIRED", at=LEASE_END)
        assert attempts_of(work, expired) == [
            attempt(1, T0, LEASE_END, "UNKNOWN", "LEASE_EXPIRED")
        ]
        assert audits_of(work, expired) == [
            audit(5, "QUEUE", work.accounts["P"], T0),
            audit(6, "UNKNOWN", None, LEASE_END, reason="LEASE_EXPIRED"),
        ]


def test_g3_refused_commands_change_nothing(flow):
    names = ["retry", "reconcile"] if flow.stage == "done" else ["retry"]
    assert [reply.name for reply in flow.refused] == names * ROUNDS
    for reply in flow.refused:
        assert_error(reply.response, 400, "INVALID_STATE")
        assert reply.before == reply.after
        assert reply.sends == 0


def test_g3_reconcile_follows_receiver(flow):
    if flow.stage == "done":
        assert flow.reconciled == []
        return
    assert len(flow.reconciled) == ROUNDS
    received = flow.stage in RECEIVED
    for work, reply, view in zip(
        flow.works, flow.reconciled, flow.views["reconciled"], strict=True
    ):
        assert reply.response.status_code == 200, reply.response.text
        assert_contract(reply.response, "reconcile")
        assert reply.response.json() == dict(
            reportId=str(work.report),
            version=7,
            status="SENT" if received else "APPROVED",
        )
        if received:
            (ref,) = refs(view)
            check_state(work, view, "ACCEPTED", 7, at=DAY, ref=ref)
        else:
            assert view.receipts == []
            check_state(work, view, "FAILED", 7, code="RECONCILED_FAILED", at=DAY)
        assert len(attempts_of(work, view)) == 1


def test_g3_retry_only_after_confirmed_nonreceipt(flow):
    if flow.stage not in UNRECEIVED:
        assert flow.retried == []
        return
    versions = [(0, 8), (0, 11), (1, 8), (2, 8)]
    assert [(index, reply.response.json()) for index, reply in flow.retried] == [
        (
            index,
            dict(
                reportId=str(flow.works[index].report),
                version=version,
                status="APPROVED",
                deliveryId=str(flow.works[index].id),
            ),
        )
        for index, version in versions
    ]
    for _, reply in flow.retried:
        assert reply.response.status_code == 202
        assert_contract(reply.response, "retry")
    # 두 번째 시도도 만료 뒤 한 시간 동안 다시 보내지 않고, 대사된 이웃 발송도 그대로다.
    assert flow.views["second_60s"] == flow.views["second_1h"]
    assert flow.views["second_60s"][1:] == flow.views["reconciled"][1:]
    work, view = flow.works[0], flow.views["second_60s"][0]
    assert view.receipts == []
    check_state(work, view, "UNKNOWN", 9, code="LEASE_EXPIRED", at=DAY_LEASE_END)
    reply = flow.second_reconciled
    assert reply is not None and reply.response.status_code == 200
    assert_contract(reply.response, "reconcile")


def test_g3_at_most_one_receipt_and_complete_history(flow):
    assert flow.views["later"] == flow.last
    for index, (work, view) in enumerate(zip(flow.works, flow.last, strict=True)):
        assert len(view.receipts) == 1
        attempts, audits = final_history(flow, index)
        assert attempts_of(work, view) == attempts
        assert audits_of(work, view) == audits
        end = audits[-1]
        (ref,) = refs(view)
        check_state(work, view, "ACCEPTED", end["version"], at=end["at"], ref=ref)


def test_g3_past_rows_and_neighbors_preserved(flow):
    """끝난 시도와 감사는 이후 모든 관찰에서 모든 열이 같고 이웃 자료도 처음과 같다."""
    for index, work in enumerate(flow.works):
        views = [views[index] for views in flow.views.values()]
        history = [work.queued, flow.stops[index].after, *views]
        for earlier, later in zip(history, history[1:], strict=False):
            assert earlier.db["audit"].items() <= later.db["audit"].items()
            ended = {
                key: row
                for key, row in earlier.db["attempts"].items()
                if row["ended_at"] is not None
            }
            assert ended.items() <= later.db["attempts"].items()
            count = len(earlier.receipts)
            assert later.receipts[:count] == earlier.receipts
        for view in history:
            assert view.db["reports"].keys() == work.seeded["reports"].keys()
            for table in ("generations", "recipients", "logs"):
                assert view.db[table] == work.seeded[table]
            assert (
                view.db["reports"][work.neighbor,]
                == work.seeded["reports"][work.neighbor,]
            )
            assert {
                key: row
                for key, row in view.db["audit"].items()
                if key[0] == work.neighbor
            } == {
                key: row
                for key, row in work.seeded["audit"].items()
                if key[0] == work.neighbor
            }


def test_g3_delivery_api_matches_history(flow):
    def iso(value):
        return value and value.astimezone(UTC).isoformat().replace("+00:00", "Z")

    for index, work in enumerate(flow.works):
        for view in [flow.stops[index].after, *(v[index] for v in flow.views.values())]:
            assert view.api.status_code == 200, view.api.text
            assert_contract(view.api, "delivery")
            row = view.db["deliveries"][work.id,]
            assert view.api.json() == dict(
                id=str(work.id),
                reportId=str(work.report),
                state=row["state"],
                createdAt=iso(row["created_at"]),
                acceptedAt=iso(row["accepted_at"]),
                providerRef=row["provider_ref"],
                errorCode=row["error_code"],
                practice=False,
                attempts=[
                    dict(
                        attemptNo=a["attempt_no"],
                        startedAt=iso(a["started_at"]),
                        endedAt=iso(a["ended_at"]),
                        outcome=a["outcome"],
                        errorCode=a["error_code"],
                    )
                    for a in attempts_of(work, view)
                ],
            )
