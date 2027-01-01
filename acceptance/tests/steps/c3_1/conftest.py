from uuid import uuid4
import pytest
from sqlalchemy import create_engine, text
from app import db
from tests.hardening.c.faults.support import isolated_database, libpq
from tests.support import effects
from tests.support import journey as suite
from tests.evaluation.c3_1 import Journey

fixed_clock = suite.fixed_clock
client = suite.client
transport = suite.transport
owner = suite.owner


@pytest.fixture
def pending(client, owner, transport, monkeypatch):
    install, events = transport
    install("ok")
    with isolated_database() as (url, restricted):
        engine = create_engine(restricted)
        fresh = create_engine(url)
        monkeypatch.setattr(db, "engine", engine)
        monkeypatch.setattr(suite.ingest, "engine", engine)
        snapshot = effects.snapshot
        monkeypatch.setattr(effects, "snapshot", lambda: snapshot(libpq(url)))
        try:
            with fresh.begin() as tx, owner.connect() as src:
                for org in ("O1", "O2", "extra"):
                    tx.execute(
                        text("INSERT INTO organizations(id,name) VALUES (:id,:name)"),
                        dict(id=org, name=org),
                    )
                for name in ("p1", "r1", "p2", "r2", "admin"):
                    account = (
                        src.execute(
                            text(
                                "SELECT org_id,email,password_hash,role FROM accounts WHERE email=:email"
                            ),
                            dict(email=name + "@example.test"),
                        )
                        .mappings()
                        .one()
                    )
                    uid = uuid4()
                    tx.execute(
                        text(
                            "INSERT INTO accounts(id,org_id,email,password_hash,role) VALUES (:id,:org_id,:email,:password_hash,:role)"
                        ),
                        dict(account, id=uid),
                    )
                    if account["role"] == "REQUESTER":
                        tx.execute(
                            text(
                                "INSERT INTO course_assignments(org_id,id,account_id,start_on) VALUES (:org,:id,:id,'2020-01-01')"
                            ),
                            {"org": account["org_id"], "id": uid},
                        )
            j = Journey(client, fresh, "1", events)
            j.prepare()
            yield j
        finally:
            fresh.dispose()
            engine.dispose()


@pytest.fixture
def queued(pending):
    pending.approve()
    pending.queue()
    return pending
