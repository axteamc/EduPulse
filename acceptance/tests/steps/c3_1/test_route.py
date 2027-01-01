from dataclasses import replace
from uuid import uuid4

import pytest
from modules.delivery.adapters import LocalBlockedAdapter, default_adapters


def test_t1_synthetic_only(monkeypatch):
    from modules.delivery.trial import Route, open_trial

    route = Route("lab", None, uuid4(), 1, "local/one", "one@example.invalid")
    assert open_trial((route,), "lab", None) == route
    assert open_trial((route,), "lab", "new") is None
    for mode in ("demo", "", "production"):
        monkeypatch.setenv("D0_MODE", mode)
        with pytest.raises(ValueError):
            open_trial((route,), "lab", None)
        assert isinstance(default_adapters()["EMAIL"], LocalBlockedAdapter)


def test_g1_closed_routes():
    from modules.delivery.trial import Route, open_trial

    route = Route("extra", "new", uuid4(), 1, "local/two", "two@example.invalid")
    assert open_trial((route,), "extra", "new") == route
    assert open_trial((route,), "other", "new") is None
    assert open_trial((route,), "extra", None) is None
    for bad in ("x@example.org", "a,b@example.invalid", "a\r\nCc: b@example.invalid"):
        with pytest.raises(ValueError):
            open_trial((replace(route, address=bad),), "extra", "new")
    with pytest.raises(ValueError):
        open_trial((route, replace(route, org="other")), "extra", "new")


def test_t1_approval_queue(queued):
    j = queued
    assert j.detail()["state"] == "QUEUED"
    assert not j.detail()["attempts"]
    assert not j.mail.calls
    j.check("APPROVED", "QUEUE")


def test_g1_other_org(queued):
    j = queued
    other = j.other_org
    for path in (j.path, j.delivery):
        assert other.deny("r", path, None, 404, "NOT_FOUND") == other.deny(
            "r", path.split("/")[0] + "/" + str(uuid4()), None, 404, "NOT_FOUND"
        )
    assert not other.api("r", "reports")["items"]
    assert j.route.ref not in str(j.api("r", "recipients"))
    assert str(j.route.recipient) not in str(other.api("r", "recipients"))
