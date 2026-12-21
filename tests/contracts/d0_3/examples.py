"""Synthetic producers only. No outbound transport."""

from dataclasses import asdict
from datetime import UTC, datetime
from uuid import UUID
from fastapi import HTTPException
from core.ports import Actor, Scope, Window

scope = Scope(Actor(UUID(int=1), "O1", "REQUESTER"), "O1", UUID(int=2))
window = Window(str(UUID(int=3)), "2025-02-17", None)
recipient = dict(
    id=str(UUID(int=4)),
    version=1,
    userId="U1",
    channel="EMAIL",
    maskedLabel="u***",
    available=True,
)


class FixedClock:
    def now(self):
        return datetime(2025, 3, 2, 15, tzinfo=UTC)


class Analytics:
    @staticmethod
    def weekly(s, w):
        if s.orgId != scope.orgId or w != window:
            raise HTTPException(422, "INVALID_INPUT")
        metrics = dict(
            observed=1,
            active=0,
            activeRate=0,
            sessions=0,
            meanMinutes=None,
            progressPairs=0,
            meanProgress=None,
            watch=0,
            high=1,
            stalled=0,
            riskTotal=1,
        )
        return asdict(w) | dict(metrics=metrics, shortWindow=False, metricVersion="v1")

    def risk_for(self, s, w, user_id):
        self.weekly(s, w)
        if user_id != "U1":
            return None
        return dict(
            userId=user_id,
            lastActive="2025-02-17",
            gapDays=14,
            band="HIGH",
            stalled=None,
        )


class Delivery:
    def __init__(self, record):
        self.record = record

    def resolve(self, s, id, version):
        if s.orgId != scope.orgId or id != self.record["id"]:
            raise HTTPException(404, "NOT_FOUND")
        if version != self.record["version"]:
            raise HTTPException(409, "RECIPIENT_CHANGED")
        if not self.record["available"]:
            raise HTTPException(400, "RECIPIENT_UNAVAILABLE")
        return self.record.copy()


class BlockedReceiver:
    def send(self, *args, **kwargs):
        raise RuntimeError("external transport disabled")


snapshot = dict(
    body="e\u0301\r\nA",
    facts={"rendererVersion": "v1", "n": [1e-7, 10.0, -0.0, None]},
    channel="EMAIL",
    recipientId=recipient["id"],
    recipientVersion=1,
    rendererVersion="v1",
)
expected_digest = "eb39b95c3aaf88ac60517e190ef67907812a4466873a393e7b42c3890d716ed6"
