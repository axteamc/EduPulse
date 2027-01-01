"""전용 빈 Compose에서만 명시적으로 실행하는 브라우저 동행 시험."""

from datetime import timedelta
from pathlib import Path
from time import monotonic, sleep
from app import clock
from main import app
from fastapi.testclient import TestClient
from sqlalchemy import text
from tests.evaluation.c3_1 import Journey, suite

owner = suite.owner
transport = suite.transport


def pause(stage):
    root = Path("/trial")
    (root / stage).touch()
    deadline = monotonic() + 90
    while not (root / (stage + ".ok")).exists():
        if monotonic() > deadline:
            raise TimeoutError(stage)
        sleep(0.2)


def test_live(owner, transport, monkeypatch):
    assert Path("/trial/start").exists()
    with owner.begin() as tx:
        assert tx.scalar(text("SELECT count(*) FROM generations")) == 0
        tx.execute(text("INSERT INTO organizations(id,name) VALUES ('extra','extra')"))
    today = clock.now().date()
    monkeypatch.setattr(
        suite,
        "PERIOD",
        f"from={today - timedelta(days=1)}T00:00:00Z&until={today + timedelta(days=1)}T00:00:00Z",
    )
    install, events = transport
    install("ok")
    with TestClient(app) as client:
        j = Journey(client, owner, "1", events)
        j.prepare()
        pause("pending")
        j.approve()
        pause("approved")
        j.queue()
        if Path("/trial/recover").exists():
            j.mail.fault = "reject"
            assert j.run().state == "FAILED"
            pause("failed")
            j.retry()
            j.mail.fault = "lost"
            assert j.run().state == "UNKNOWN"
            pause("unknown")
            evidence = j.reconciliation_evidence(8)
            assert evidence["outcome"] == "ACCEPTED"
            assert (
                j.api(
                    "m",
                    j.delivery + "/reconcile",
                    evidence,
                )["version"]
                == 9
            )
            j.history.append("RECONCILE")
            j.check("SENT", "RECONCILE")
            assert len(j.mail.calls) == 2
        else:
            assert j.run().state == "ACCEPTED"
            assert j.observe()["localMatch"]
        pause("sent")
