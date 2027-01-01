"""합성 두 기관에서 종류별로 같은 배치의 전체 여정을 검증한다."""

from uuid import uuid4
from decimal import Decimal
import json
from sqlalchemy import text
from modules.delivery import worker as delivery
from modules.delivery.adapters import AdapterResult
from modules.delivery.message import render_message
from modules.ingest import worker as ingest
from modules.generation import worker
from modules.generation.api import reset_rate_limits
from tests.support import accounts as base
from tests.support import model_transport as test_calls
from tests.support.events import row, to_csv, upload_form
from tests.support.http import auth
from tests.support.effects import unchanged_database
from tests.support import call_checks as b41


owner = base.owner
client = base.client
fixed_clock = base.fixed_clock
transport = test_calls.transport
PERIOD = "from=2025-03-01T00:00:00Z&until=2025-03-04T00:00:00Z"


class Inbox:
    def __init__(self):
        self.receipts = []

    def send(self, payload):
        self.receipts.append(payload)
        return AdapterResult("ACCEPTED", provider_ref="local")


class Journey:
    def __init__(self, client, owner, n, events):
        self.client = client
        self.owner = owner
        self.org = "O" + n
        self.other = "O2" if n == "1" else "O1"
        self.root = f"/api/v1/orgs/{self.org}/"
        self.headers = {
            role: auth(client, name)
            for role, name in [("r", "r" + n), ("p", "p" + n), ("m", "admin")]
        }
        self.events = events
        # 한 사람은 한 주에 안내 한 건이라 여정마다 다른 학습자를 쓴다.
        self.learner = "U1-" + uuid4().hex[:8]
        self.inbox = Inbox()
        reset_rate_limits()

    def api(self, role, path, data=None, status=200, key=None, **kwargs):
        method = (
            "PATCH" if data and "body" in data else "POST" if data or kwargs else "GET"
        )
        headers = self.headers[role] | {"Idempotency-Key": key or str(uuid4())}
        res = self.client.request(
            method,
            self.root + path,
            headers=headers,
            json=data,
            **kwargs.get("form", {}),
        )
        assert res.status_code == status, (
            path,
            res.status_code,
            res.json().get("code"),
        )
        return json.loads(res.content, parse_float=Decimal)

    def deny(self, role, path, data, status, code):
        counts = (len(self.events), len(self.inbox.receipts))
        with unchanged_database():
            response = self.api(role, path, data, status)
            assert response["code"] == code
        assert counts == (len(self.events), len(self.inbox.receipts))
        return {k: v for k, v in response.items() if k != "requestId"}

    def load(self):
        rows = [
            row(self.org, user_id=self.learner, event_time="2025-02-01 10:00:00"),
            row(self.org, user_id="U2"),
        ]
        batch = self.api("r", "batches", status=202, form=upload_form(to_csv(rows)))[
            "id"
        ]
        assert ingest.run_once()
        assert self.api("r", "batches/" + batch)["state"] == "SUCCEEDED"
        quality = self.api("r", "batches/" + batch + "/quality")
        assert quality["total"] == quality["accepted"] == 2

        def get(path):
            return self.api(
                "r",
                "analytics/"
                + path
                + "?batchId="
                + batch
                + "&weekStart="
                + base.WEEK_START,
            )

        weekly = get("weekly")
        m = weekly["metrics"]
        assert (
            m["active"],
            m["observed"],
            m["activeRate"],
            m["sessions"],
            m["watch"],
            m["high"],
            m["stalled"],
        ) == (1, 2, 50, 0, 0, 1, 0)
        assert get("risks")["items"] == [
            dict(
                userId=self.learner,
                lastActive="2025-02-01",
                gapDays=22,
                band="HIGH",
                stalled=None,
            )
        ]
        summary = get("diagnostics/summary")
        assert (
            summary["metricVersion"] == weekly["metricVersion"]
            and summary["stallCourses"] == 0
        )
        diagnostics = get("diagnostics")["items"]
        assert len(diagnostics) == 8
        (stall,) = [
            item
            for item in diagnostics
            if item["code"] == "COURSE_STALL" and item["metric"] == "stallRate"
        ]
        assert (
            stall["courseId"] == "K1"
            and stall["denominator"] == 0
            and stall["candidate"] is None
        )
        self.batch = batch

    def body(self, user, org=None):
        recipient = base._make_recipient(self.owner, org=org or self.org, user_id=user)
        return dict(
            kind="PERSONAL_COACHING" if user else "ORG_SUMMARY",
            batchId=self.batch,
            weekStart=base.WEEK_START,
            courseId=None,
            recipientId=str(recipient),
            recipientVersion=1,
        )

    def generate(self, body):
        key = str(uuid4())
        ticket = self.api("r", "generations", body, 202, key)
        with unchanged_database():
            assert self.api("r", "generations", body, 202, key) == ticket
        gen = ticket["id"]
        assert self.api("r", "generations/" + gen)["state"] == "QUEUED"
        assert worker.run_once() and not worker.run_once()
        state = self.api("r", "generations/" + gen)
        assert state["state"] == "SUCCEEDED", state["errorCode"]
        original = "reports/" + state["reportId"]
        draft = self.api("r", original)
        assert (
            draft["version"] == 1
            and draft["status"] == "DRAFT"
            and draft["parentId"] is None
        )
        assert (
            draft["facts"]["batchId"] == self.batch
            and draft["recipientId"] == body["recipientId"]
        )
        (log,) = self.api("m", "llm-calls?" + PERIOD + "&generationId=" + gen)["items"]
        assert log["requestId"] == key and log["result"] == "OK"
        (audit,) = self.audit(original)
        assert audit["action"] == "CREATE" and audit["requestId"] == key
        with self.owner.connect() as db:
            record = (
                db.execute(
                    text("""SELECT l.*,g.facts FROM llm_call_logs l JOIN generations g
            ON (l.org_id,l.generation_id)=(g.org_id,g.id) WHERE l.org_id=:org AND l.generation_id=:gen"""),
                    dict(org=self.org, gen=gen),
                )
                .mappings()
                .one()
            )
        assert b41.verify_call(log, record) == log["costUsd"]
        output = json.loads(record["safe_output"], object_pairs_hook=b41.unique_fields)
        assert set(output) == {"summary", "observation", "action"}
        assert draft["body"] == (
            f"## 요약\n{output['summary']}\n\n"
            f"## 관찰\n{output['observation']}\n\n"
            f"## 권장 행동\n{output['action']}"
        )
        return original, draft, record

    def audit(self, path):
        return self.api("m", "audit?" + PERIOD + "&reportId=" + path.split("/")[1])[
            "items"
        ]

    def finish(self, path, draft):
        def deny_send(version):
            self.deny("p", path + "/send", dict(version=version), 400, "INVALID_STATE")

        deny_send(1)
        body = draft["body"] + "\n내용을 검토해 주세요."
        assert self.api("r", path, dict(version=1, body=body))["version"] == 2
        assert self.api("r", path + "/submit", dict(version=2))["status"] == "PENDING"
        deny_send(3)
        assert (
            self.api("p", path + "/reject", dict(version=3, reason="행동 제안 보완"))[
                "status"
            ]
            == "REJECTED"
        )
        deny_send(4)
        rejected = self.api("r", path)
        assert (
            rejected["body"] == body and rejected["rejectionReason"] == "행동 제안 보완"
        )
        clone = (
            "reports/"
            + self.api("r", path + "/clone", dict(version=4), 201)["reportId"]
        )
        copy = self.api("r", clone)
        assert copy["parentId"] == draft["reportId"] and copy["version"] == 1
        for k in ("generationId", "recipientId", "recipientVersion", "facts"):
            assert copy[k] == draft[k]
        self.api("r", clone + "/submit", dict(version=1))
        final = draft["body"] + "\n궁금한 점은 담당자에게 알려 주세요."
        assert self.api("p", clone, dict(version=2, body=final))["version"] == 3
        assert (
            self.api("p", clone + "/approve", dict(version=3))["status"] == "APPROVED"
        )
        self.deny("p", clone, dict(version=4, body=body), 400, "REPORT_LOCKED")
        with self.owner.connect() as db:
            target = db.execute(
                text("""SELECT channel, secret_ref FROM recipients
                     WHERE org_id=:org AND id=:recipient AND version=:version"""),
                dict(
                    org=self.org,
                    recipient=draft["recipientId"],
                    version=draft["recipientVersion"],
                ),
            ).one()
        before = len(self.inbox.receipts)
        self.api("p", clone + "/send", dict(version=4), 202)
        assert delivery.run_once(adapters={"EMAIL": self.inbox})
        assert delivery.run_once(adapters={"EMAIL": self.inbox}) is None
        assert len(self.inbox.receipts) == before + 1
        sent = self.api("p", clone)
        assert sent["status"] == "SENT" and sent["body"] == final
        received = self.inbox.receipts[-1]
        if (
            received.channel != target.channel
            or received.target_ref != target.secret_ref
        ):
            raise ValueError("target")
        with self.owner.connect() as db:
            rows = db.execute(
                text(
                    """SELECT parent_id,approval_hash,id FROM reports WHERE org_id=:org AND generation_id=:gen"""
                ),
                dict(org=self.org, gen=draft["generationId"]),
            ).all()
        assert len(rows) == 2
        (approved,) = [r for r in rows if r.parent_id]
        assert (
            str(approved.id) == sent["reportId"]
            and approved.approval_hash == received.approval_hash
        )
        assert received.body == render_message(draft["facts"], final)
        assert self.api("r", path) == rejected
        for report, last in ((path, 4), (clone, 6)):
            assert sorted(a["version"] for a in self.audit(report)) == list(
                range(1, last + 1)
            )
