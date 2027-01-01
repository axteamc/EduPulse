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
