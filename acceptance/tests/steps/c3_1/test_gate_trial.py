"""승인 후 주소 해석 중 변경, 제공자 증거 불일치와 대사 경계."""

import pytest
from modules.delivery import worker


def test_gate_revoke_during_resolution(queued, monkeypatch):
    j = queued
    resolve = j.mail.resolve

    def revoke(ref):
        address = resolve(ref)
        j.change("revoke")
        return address

    monkeypatch.setattr(j.mail, "resolve", revoke)
    result = j.run()
    assert not j.mail.calls and not j.mail.receipts and not j.mail.inboxes
    assert result.state == "FAILED"


def test_gate_expired_during_resolution(queued, monkeypatch, fixed_clock):
    j = queued
    resolve = j.mail.resolve

    def expire(ref):
        address = resolve(ref)
        fixed_clock.advance(seconds=60)
        assert worker.expire_leases() == 1
        return address

    monkeypatch.setattr(j.mail, "resolve", expire)
    attempt = j.claim()
    result = j.adapter.dispatch(attempt)
    assert not j.mail.calls and not j.mail.inboxes
    assert not result.applied and j.detail()["state"] == "UNKNOWN"


def test_gate_rejection_with_receipt(queued, monkeypatch):
    j = queued
    submit = j.mail.submit

    def contradictory(*args):
        _, ref = submit(*args)
        return "REJECTED", ref

    monkeypatch.setattr(j.mail, "submit", contradictory)
    result = j.run()
    assert len(j.mail.inboxes) == 1
    assert result.state == "UNKNOWN"
    j.deny("p", j.delivery + "/retry", dict(version=6), 400, "INVALID_STATE")


@pytest.mark.parametrize("damage", ["missing", "envelope", "receipt"])
def test_gate_reconcile_evidence(queued, damage):
    j = queued
    j.mail.fault = "lost"
    assert j.run().state == "UNKNOWN"
    key = j.adapter.delivery
    ref, envelope = j.mail.receipts[key]
    if damage == "missing":
        j.mail.receipts.clear()
    elif damage == "envelope":
        j.mail.receipts[key] = (ref, (j.book[1].address,))
    else:
        j.mail.receipts[key] = ("receipt-" + "0" * 32, envelope)
    before = j.detail()
    try:
        j.reconcile()
    except (AssertionError, ValueError):
        # 증거 불일치로 중단하더라도 이미 잘못 대사된 결과를 허용하지 않는다.
        assert j.detail() == before
    assert j.detail()["state"] == "UNKNOWN"
    j.check("APPROVED", "UNKNOWN")
    assert len(j.mail.calls) == len(j.mail.inboxes) == 1
