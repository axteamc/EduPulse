"""합성 수신처와 격리된 CQ3 시험 환경."""

import json
from contextlib import contextmanager
from dataclasses import dataclass
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app import clock, db
from fastapi.testclient import TestClient
from main import app
from modules.delivery import adapters, worker
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from tests.support.state import (
    BODY,
    EARLIER,
    NOW,
    seed,
    seed_report,
    snapshot,
)
from tests.hardening.c.faults.support import isolated_database
from tests.support.http import auth

ORG = "cq3"
ROOT = f"/api/v1/orgs/{ORG}"
ROUTING = {
    "personal": ("EMAIL", "secret://cq3/user", "learner@example.test"),
    "office": ("EMAIL", "secret://synthetic/b", "office@example.test"),
    "slack": ("SLACK", "secret://cq3/team", "https://hooks.example.test/cq3/team"),
}


@dataclass(frozen=True)
class Receipt:
    payload: adapters.DeliveryPayload
    number: str


class Adapter:
    def __init__(self, sinks, channel):
        self.sinks = sinks
        self.channel = channel

    def send(self, payload):
        sinks = self.sinks
        sinks.calls.append((self.channel, payload))
        destination = sinks.routes.get((self.channel, payload.target_ref))
        if destination is None or payload.channel != self.channel:
            raise adapters.DeliveryRejectedError()
        if sinks.reject:
            raise adapters.DeliveryRejectedError("rejected " + destination)
        number = f"receipt-{len(sinks.calls)}"
        sinks.boxes[destination].append(Receipt(payload, number))
        return adapters.AdapterResult("ACCEPTED", number)


class Sinks:
    def __init__(self):
        self.routes = {(c, r): d for c, r, d in ROUTING.values()}
        self.boxes = {d: [] for d in self.routes.values()}
        self.calls = []
        self.reject = False
        self.adapters = {c: Adapter(self, c) for c in ("EMAIL", "SLACK")}


def inputs(batch, course, user):
    personal = None
    if user:
        personal = dict(
            userId=user, lastActive="2025-02-09", gapDays=14, band="HIGH", stalled=True
        )
    return dict(
        batchId=str(batch),
        weekStart="2025-02-17",
        courseId=course,
        metricVersion="v1",
        rendererVersion="v2",
        personal=personal,
        metrics=dict(
            observed=4,
            active=1,
            activeRate=25,
            sessions=2,
            meanMinutes=30,
            progressPairs=1,
            meanProgress=20,
            watch=2,
            high=1,
            stalled=0,
            riskTotal=3,
        ),
    )


def populate(tx, accounts):
    office, _ = seed(tx, ORG, accounts, "PENDING")
    batch = tx.scalar(text("SELECT id FROM batches WHERE org_id=:org"), {"org": ORG})
    original = tx.scalar(
        text("SELECT id FROM recipients WHERE org_id=:org"), {"org": ORG}
    )
    ids, sources = {}, {}
    for name, (channel, ref, _) in ROUTING.items():
        user = "U-4" if name == "personal" else None
        course = "course-b" if name == "office" else name
        recipient, report = original, office
        if name != "office":
            recipient = uuid4()
            shared = dict(
                org=ORG,
                batch=batch,
                recipient=recipient,
                author=accounts["R"],
                earlier=EARLIER,
                kind="PERSONAL_COACHING" if user else "ORG_SUMMARY",
            )
            tx.execute(
                text("""INSERT INTO recipients
                (org_id,id,user_id,channel,masked_label,secret_ref,version,active,consent_at)
                VALUES (:org,:recipient,:user,:channel,'c***',:ref,3,true,:earlier)"""),
                shared | dict(user=user, channel=channel, ref=ref),
            )
            report, _ = seed_report(tx, shared, accounts, "PENDING", course)
        facts = inputs(batch, course, user)
        tx.execute(
            text("""UPDATE generations SET facts=CAST(:facts AS jsonb)
            WHERE org_id=:org AND course_id=:course AND recipient_id=:recipient"""),
            dict(org=ORG, course=course, recipient=recipient, facts=json.dumps(facts)),
        )
        ids[name] = report
        sources[name] = dict(
            body=BODY,
            facts=facts,
            channel=channel,
            recipientId=str(recipient),
            recipientVersion=3,
            rendererVersion="v2",
        )
    return ids, sources


@contextmanager
def laboratory():
    with (
        isolated_database() as (owner_url, api_url),
        pytest.MonkeyPatch.context() as patch,
    ):
        owner = create_engine(owner_url, poolclass=NullPool)
        patch.setattr(db, "engine", create_engine(api_url, poolclass=NullPool))
        patch.setattr(clock, "CLOCK", clock.FixedClock(NOW))
        sinks = Sinks()
        for module in (worker, adapters):
            patch.setattr(module, "default_adapters", lambda: sinks.adapters)
        accounts = {role: uuid4() for role in ("R", "P")}
        with owner.begin() as tx:
            ids, sources = populate(tx, accounts)
        actor = accounts["P"]
        with TestClient(app) as client:
            yield SimpleNamespace(
                owner=owner,
                client=client,
                actor=actor,
                headers=auth(client, str(actor)),
                sinks=sinks,
                ids=ids,
                sources=sources,
                read=lambda: snapshot(owner, ORG, actor),
            )
