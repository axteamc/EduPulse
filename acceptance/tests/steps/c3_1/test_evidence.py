from dataclasses import replace
import pytest
from tests.support.effects import unchanged_database


def test_g3_false_positives(queued):
    j = queued
    j.run()
    with unchanged_database():
        result = j.observe()
        assert result == dict(
            approved=True,
            requested=True,
            accepted=True,
            received=False,
            match=False,
            end=None,
            localMatch=True,
        )
        first, second, last = j.samples
        (item,) = last.messages
        for samples in (
            [],
            [last],
            [first, last],
            [second, first, last],
            [first, replace(second, run="other"), last],
            [first, second, replace(last, report="other")],
            [first, second, replace(last, version=4)],
            [first, second, replace(last, at=second.at)],
            [replace(first, messages=(item,)), second, last],
            [first, replace(second, messages=(item,)), last],
            [first, second, replace(last, messages=())],
            [first, second, replace(last, messages=(item, item))],
        ):
            with pytest.raises(ValueError):
                j.evaluate(samples)
        for altered in (
            replace(item, body=item.body + " "),
            replace(item, address="other"),
            replace(item, ref="wrong"),
            replace(item, key="other"),
        ):
            with pytest.raises(ValueError):
                j.evaluate([first, second, replace(last, messages=(altered,))])
    assert len(j.mail.calls) == 1


def test_g3_receipt_without_mail(queued):
    j = queued
    j.run()
    assert j.detail()["state"] == "ACCEPTED"
    assert len(j.mail.receipts) == 1
    j.mail.inboxes.clear()
    with unchanged_database(), pytest.raises(ValueError):
        j.observe()
    assert len(j.mail.calls) == 1


def test_g3_envelope_and_headers(queued):
    j = queued
    j.run()
    (item,) = j.mail.inboxes
    key, envelope, wire, ref = item
    for header in (b"Cc", b"Bcc", b"To", b"Resent-To"):
        j.mail.inboxes[:] = [
            (key, envelope, header + b": other@example.invalid\r\n" + wire, ref)
        ]
        with pytest.raises(ValueError):
            j.mail.read()
    j.mail.inboxes[:] = [(key, envelope + ("other@example.invalid",), wire, ref)]
    with pytest.raises(ValueError):
        j.mail.read()
    assert len(j.mail.calls) == 1


def test_g3_missing_non_acceptance(queued):
    j = queued
    j.mail.fault = "offline"
    assert j.run().state == "UNKNOWN"
    j.mail.non_acceptances.clear()
    with unchanged_database():
        with pytest.raises(ValueError, match="missing or conflicting"):
            j.reconcile()
    assert j.detail()["state"] == "UNKNOWN"
    assert len(j.mail.calls) == 1 and not j.mail.inboxes
