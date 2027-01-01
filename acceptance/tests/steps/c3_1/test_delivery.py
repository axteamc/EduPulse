import pytest


def test_t2_receipt(queued):
    assert queued.run().state == "ACCEPTED"
    queued.verify_receipt()


def test_g2_revocation(queued):
    attempt = queued.claim()
    queued.change("revoke")
    assert queued.dispatch(attempt).state == "FAILED"
    assert not queued.mail.calls


def test_t3_recovery(queued):
    queued.mail.fault = "reject"
    assert queued.run().state == "FAILED"
    queued.retry()
    queued.mail.fault = None
    assert queued.run().state == "ACCEPTED"
    queued.verify_receipt()


def test_g3_local_is_incomplete(queued):
    queued.run()
    evidence = queued.observe()
    assert evidence["received"] is False and evidence["end"] is None


@pytest.mark.parametrize(
    "kind", ["version", "ref", "user", "facts", "body", "renderer", "org", "address"]
)
def test_g2_tampering(queued, kind):
    attempt = queued.claim()
    queued.change(kind)
    assert queued.dispatch(attempt).state == "FAILED"
    assert not queued.mail.calls and not queued.mail.inboxes
    queued.check("APPROVED", "FAILED")


def test_t2_two_workers(queued):
    results = queued.race_claim()
    assert results.count(None) == 1
    assert queued.dispatch(next(x for x in results if x)).state == "ACCEPTED"
    queued.verify_receipt()
    assert len(queued.mail.calls) == 1


def test_t3_exhausted(queued):
    j = queued
    j.mail.fault = "reject"
    for n in range(3):
        if n:
            j.retry()
        assert j.run().state == "FAILED"
    j.deny("p", j.delivery + "/retry", dict(version=10), 400, "RETRY_EXHAUSTED")
    assert len(j.mail.calls) == 3 and not j.mail.inboxes


@pytest.mark.parametrize("fault", ["lost", "missing", "unsafe", "offline"])
def test_t3_unknown(queued, fault):
    j = queued
    j.mail.fault = fault
    assert j.run().state == "UNKNOWN"
    j.reconcile()
    if fault == "offline":
        j.retry()
        j.mail.fault = None
        assert j.run().state == "ACCEPTED"
        j.verify_receipt()
    assert len(j.mail.inboxes) == 1


@pytest.mark.parametrize("fault", ["stop", "late"])
def test_g2_interrupted(queued, fault, fixed_clock):
    j = queued
    j.interrupt(fault, fixed_clock)
    j.reconcile()
    assert len(j.mail.calls) == len(j.mail.inboxes) == 1


def test_g2_decisions(pending):
    j = pending
    winner = j.race_decision()
    assert winner in ("APPROVE", "REJECT")
    j.actions(j.path, ["CLONE", "SUBMIT", "EDIT", winner])
    j.empty()
