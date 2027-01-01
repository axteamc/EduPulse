"""C3.1 재리뷰. 주소 조회 중 수신처의 용도 및 참조 변경과 대사 증거 충돌."""

import pytest
from tests.support.effects import unchanged_database


@pytest.mark.parametrize("kind", ["user", "ref"])
def test_gate_scope_during_resolution(queued, monkeypatch, kind):
    j = queued
    resolve = j.mail.resolve

    def replace_target(ref):
        address = resolve(ref)
        j.change(kind)
        return address

    monkeypatch.setattr(j.mail, "resolve", replace_target)
    result = j.run()
    assert not j.mail.calls and not j.mail.receipts and not j.mail.inboxes
    assert result.state == "FAILED"
    j.check("APPROVED", "FAILED")


def test_gate_conflicting_non_acceptance(queued):
    j = queued
    j.mail.fault = "lost"
    assert j.run().state == "UNKNOWN"
    key = j.adapter.delivery
    j.mail.non_acceptances[key, 1] = ("offline-" + "1" * 32, (j.route.address,))
    with unchanged_database():
        with pytest.raises(ValueError):
            j.reconciliation_evidence(6)
    assert len(j.mail.calls) == len(j.mail.inboxes) == 1
    assert j.detail()["state"] == "UNKNOWN"
