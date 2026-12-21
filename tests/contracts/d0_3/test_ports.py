from dataclasses import replace
from uuid import UUID

import pytest
from core.ports import approval_digest
from .examples import snapshot, expected_digest
from fastapi import HTTPException
from core.ports import production_modules, require_ready, lock_report
from .examples import (
    Analytics,
    BlockedReceiver,
    Delivery,
    FixedClock,
    recipient,
    scope,
    window,
)


def test_t3_a():
    analytics = Analytics()
    assert FixedClock().now().isoformat() == "2025-03-02T15:00:00+00:00"
    assert analytics.weekly(scope, window)["metrics"]["high"] == 1
    assert analytics.risk_for(scope, window, "U2") is None
    with pytest.raises(HTTPException) as exc:
        analytics.weekly(scope, replace(window, weekStart="2025-02-10"))
    assert exc.value.status_code == 422


def test_t3_b():
    assert approval_digest(snapshot) == expected_digest
    analytics = Analytics()
    summary = analytics.weekly(scope, window)
    target = Delivery(recipient).resolve(scope, str(UUID(int=4)), 1)
    risk = analytics.risk_for(scope, window, target["userId"])
    assert (summary["weekStart"], risk["band"], target["maskedLabel"]) == (
        "2025-02-17",
        "HIGH",
        "u***",
    )
    assert set(target) == {
        "id",
        "version",
        "userId",
        "channel",
        "maskedLabel",
        "available",
    }


def test_t3_c():
    assert approval_digest(snapshot | {"body": "é\nA"}) == expected_digest
    with pytest.raises(ValueError):
        approval_digest(snapshot | {"rendererVersion": "v2"})
    for org, version, available, status in [
        ("O2", 1, True, 404),
        ("O1", 2, True, 409),
        ("O1", 1, False, 400),
    ]:
        s = replace(scope, actor=replace(scope.actor, orgId=org), orgId=org)
        with pytest.raises(HTTPException) as exc:
            Delivery(recipient | {"available": available}).resolve(
                s, recipient["id"], version
            )
        assert exc.value.status_code == status
    with pytest.raises(RuntimeError, match="disabled"):
        BlockedReceiver().send(recipient["id"])


def test_t3_production_rejects_missing_and_doubles(monkeypatch):
    def missing(name):
        raise ModuleNotFoundError(name)

    monkeypatch.setattr("core.ports.import_module", missing)
    doubles = {"A": Analytics(), "B": lock_report, "C": Delivery(recipient)}
    for registry in ({}, doubles):
        with pytest.raises(RuntimeError):
            require_ready(registry)
    with pytest.raises(RuntimeError, match="incomplete"):
        production_modules()
    assert set(doubles) == {"A", "B", "C"}
