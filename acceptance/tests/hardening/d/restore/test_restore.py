import json
import os
from pathlib import Path


def evidence(stage):
    data = json.loads(Path(f"/out/{stage}.json").read_text())
    assert data["run"] == os.environ["DRILL_ID"]
    assert data["stage"] == stage
    return data


def test_g1_install():
    a, b = (evidence(stage) for stage in ("a", "b"))
    assert a["cluster"] != b["cluster"]
    assert a["volume"] != b["volume"]
    for db in (a, b):
        assert db["database"] == "edupulse_d0"
        assert db["seed"] == db["again"]
        assert db["counts"] == [2, 6, 6, 2, 4, 4, 0, 0, 0]


def test_g2_restart_restore():
    base = evidence("base")
    for stage in ("restart", "restore"):
        assert evidence(stage)["snapshot"] == base["snapshot"]


def test_g3_replay():
    for stage in ("restart", "restore"):
        assert evidence(stage)["workers"] == [0, 0]
        assert evidence(stage)["after"] == evidence("base")["snapshot"]
        assert evidence(stage)["replay"] == evidence("base")["response"]


def test_g1_independent():
    base = evidence("base")
    assert base["cluster"] == evidence("a")["cluster"]
    assert evidence("isolated")["seed"] == evidence("b")["seed"]
    assert evidence("isolated")["cluster"] == evidence("b")["cluster"]
    assert base["status"] == 200
    assert base["approved"] == ["APPROVED", 3]
    snap = base["snapshot"]
    assert (
        snap["approval"]["stored"] == snap["approval"]["computed"] == base["expected"]
    )
    for name in ("commands", "reports", "report_audit_logs", "generations"):
        assert snap["counts"][name]["total"] == 1
    for name in ("deliveries", "delivery_attempts"):
        assert snap["counts"][name]["total"] == 0


def test_g2_identity():
    a, b = evidence("a"), evidence("b")
    restart, restore = evidence("restart"), evidence("restore")
    assert restart["started"] != evidence("base")["started"]
    for current, initial, name in (
        (restart, a, "edupulse_d0"),
        (restore, b, "restored"),
    ):
        assert current["cluster"] == initial["cluster"]
        assert current["volume"] == initial["volume"]
        assert current["database"] == name


def test_g2_detect_drift():
    assert evidence("drift")["detected"] == {
        "missing": "counts",
        "grant": "rights",
        "revoke": "rights",
        "body": "computed",
        "hash": "stored",
    }
    assert evidence("damaged")["rejected"] is True


def test_g3_evidence():
    import pytest
    from tests.hardening.d.restore.monitor import Monitor, validate

    run = os.environ["DRILL_ID"]
    observations = {stage: evidence(stage) for stage in ("base", "restart", "restore")}
    validate(run, observations)
    with pytest.raises(ValueError, match="missing"):
        validate(run, {"base": observations["base"]})
    with pytest.raises(ValueError, match="stale"):
        validate("previous", observations)
    monitor = Monitor()
    monitor.bind()
    from modules.delivery.worker import default_adapters

    default_adapters()["EMAIL"].send(None)
    assert monitor.counts() == [1, 1]
    with pytest.raises(ValueError, match="send"):
        validate(
            run,
            observations | {"base": observations["base"] | {"send": monitor.counts()}},
        )
    for key in ("restart", "backup", "restore"):
        assert evidence("times")[key] > 0
