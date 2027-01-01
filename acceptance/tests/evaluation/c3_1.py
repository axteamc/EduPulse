"""C3.1 합성 기관 요약. 명령은 HTTP, 관찰은 별도 연결과 메일함으로 한다."""

from uuid import uuid4, UUID
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from datetime import datetime
from email.parser import BytesParser
from email.policy import strict
from modules.delivery import worker
from modules.delivery.trial import Approval, TrialEmail
from sqlalchemy import text, event
from app import db as app_db, clock
from dataclasses import dataclass
import re
import pytest
from tests.support import effects
from tests.support import call_checks as b41
from modules.delivery.trial import Route, open_trial
from tests.support import journey as suite
from tests.support.effects import unchanged_database


@dataclass(frozen=True)
class Message:
    key: str
    ref: str
    address: str
    body: str


@dataclass(frozen=True)
class Sample:
    run: str
    report: str
    version: int
    at: datetime
    messages: tuple[Message, ...]


class Mail:
    def __init__(self):
        self.calls = []
        self.receipts = {}
        self.non_acceptances = {}
        self.inboxes = []
        self.routes = {}
        self.fault = None

    def read(self):
        messages = []
        for key, envelope, wire, ref in self.inboxes:
            (address,) = envelope
            msg = BytesParser(policy=strict).parsebytes(wire)
            if (
                msg.get_all("To") != [address]
                or msg["Message-ID"] != f"<{key}@example.invalid>"
                or sorted(msg.keys())
                != sorted(
                    [
                        "To",
                        "From",
                        "Message-ID",
                        "Content-Type",
                        "Content-Transfer-Encoding",
                        "MIME-Version",
                    ]
                )
                or msg.get_content_charset() != "utf-8"
                or msg.get_content_type() != "text/plain"
            ):
                raise ValueError("unexpected envelope or headers")
            messages.append(
                Message(str(key), ref, address, msg.get_content().replace("\r\n", "\n"))
            )
        return tuple(messages)

    def resolve(self, ref):
        return self.routes.get(ref)

    def submit(self, key, envelope, wire):
        self.calls.append(key)
        if self.fault == "reject":
            return "REJECTED", None
        if self.fault == "offline":
            self.non_acceptances[key, self.calls.count(key)] = (
                "offline-" + uuid4().hex,
                envelope,
            )
            raise TimeoutError
        if key not in self.receipts:
            self.receipts[key] = ("receipt-" + uuid4().hex, envelope)
            self.inboxes.append((key, envelope, wire, self.receipts[key][0]))
        ref, _ = self.receipts[key]
        if self.fault == "stop":
            raise SystemExit
        if callable(self.fault):
            self.fault()
        if self.fault == "lost":
            raise TimeoutError
        if self.fault == "missing":
            return "ACCEPTED", None
        if self.fault == "unsafe":
            return "ACCEPTED", "unexpected provider response"
        return "ACCEPTED", ref


class Journey(suite.Journey):
    def deny(self, *args):
        calls = len(self.mail.calls)
        result = super().deny(*args)
        assert len(self.mail.calls) == calls
        return result

    def prepare(self):
        self.mail = Mail()
        self.other_org = Journey(self.client, self.owner, "2", self.events)
        self.other_org.mail = self.mail
        self.other_org.load()
        self.load()
        book = []
        for org, user, key in [
            (self.org, None, "one"),
            (self.other, None, "two"),
            ("extra", "new", "three"),
        ]:
            ref = "local/" + key
            rid = suite.base._make_recipient(
                self.owner, org=org, user_id=user, secret_ref=ref
            )
            book.append(Route(org, user, rid, 1, ref, key + "@example.invalid"))
        self.book = tuple(book)
        self.mail.routes = {r.ref: r.address for r in book}
        self.route = open_trial(self.book, self.org, None)
        assert open_trial(self.book, "extra", "absent") is None
        body = dict(
            kind="ORG_SUMMARY",
            batchId=self.batch,
            weekStart=suite.base.WEEK_START,
            courseId=None,
            recipientId=str(self.route.recipient),
            recipientVersion=1,
        )
        self.deny("r", "generations", self.body("U9"), 422, "INVALID_INPUT")
        assert self.deny(
            "r",
            "generations",
            body | dict(recipientId=str(book[1].recipient)),
            404,
            "NOT_FOUND",
        ) == self.deny(
            "r", "generations", body | dict(recipientId=str(uuid4())), 404, "NOT_FOUND"
        )
        path, draft, record = self.generate(body)
        assert b41.reconcile([record], self.events) == ["OK"]
        self.original = path
        self.first = draft
        self.deny("p", path + "/send", dict(version=1), 400, "INVALID_STATE")
        revised = draft["body"] + "\n내용을 검토해 주세요."
        assert self.api("r", path, dict(version=1, body=revised))["version"] == 2
        assert self.api("r", path + "/submit", dict(version=2))["version"] == 3
        self.deny("p", path + "/send", dict(version=3), 400, "INVALID_STATE")
        assert (
            self.api("p", path + "/reject", dict(version=3, reason="행동 제안 보완"))[
                "version"
            ]
            == 4
        )
        self.deny("p", path + "/send", dict(version=4), 400, "INVALID_STATE")
        self.rejected = self.api("r", path)
        assert (
            self.rejected["body"] == revised
            and self.rejected["rejectionReason"] == "행동 제안 보완"
        )
        self.actions(path, ["CREATE", "EDIT", "SUBMIT", "REJECT"])
        clone = (
            "reports/"
            + self.api("r", path + "/clone", dict(version=4), 201)["reportId"]
        )
        copy = self.api("r", clone)
        assert copy["parentId"] == draft["reportId"] and copy["version"] == 1
        for k in ("generationId", "facts", "recipientId", "recipientVersion"):
            assert copy[k] == draft[k]
        assert copy["facts"]["personal"] is None and copy["facts"]["courseId"] is None
        assert self.api("r", clone + "/submit", dict(version=1))["version"] == 2
        self.final = draft["body"] + "\n궁금한 점은 담당자에게 알려 주세요."
        assert self.api("p", clone, dict(version=2, body=self.final))["version"] == 3
        self.path = clone
        self.samples = []
        self.sample()
        self.before_approval = clock.SystemClock().now()
        self.actions(clone, ["CLONE", "SUBMIT", "EDIT"])
        self.empty()

    def actions(self, path, expected):
        assert sorted((a["version"], a["action"]) for a in self.audit(path)) == list(
            enumerate(expected, 1)
        )

    def empty(self):
        with self.owner.connect() as db:
            assert (
                db.scalar(
                    text("SELECT count(*) FROM deliveries WHERE org_id=:org"),
                    dict(org=self.org),
                )
                == 0
            )
        assert not self.mail.calls and not self.mail.receipts and not self.mail.inboxes

    def approve(self):
        assert (
            self.api("p", self.path + "/approve", dict(version=3))["status"]
            == "APPROVED"
        )
        self.approved = self.api("p", self.path)
        assert self.first["facts"]["rendererVersion"] == "v4"
        with self.owner.connect() as db:
            digest = db.scalar(
                text("SELECT approval_hash FROM reports WHERE org_id=:org AND id=:id"),
                dict(org=self.org, id=self.approved["reportId"]),
            )
        expected = (
            "[근거] 2025년 2월 17일 ~ 23일 · 기관 전체\n- 이번 주 학습 참여율 50.00% (2명 중 1명)\n"
            "- 한 번에 공부한 시간 자료 없음\n- 학습을 쉬고 있는 사람: 7~13일 0명 · 14일 이상 1명\n"
            "- 지난주 학습 참여율 0.00% (1명 중 0명) · 이번 주가 50.00%p 높음\n- 지난주 한 번에 공부한 시간 자료 없음\n"
            "- 안내가 필요한 학습자: 계속 들을지 묻기 0명 · 다시 시작 돕기 1명 · 지금 안내할 수 있는 사람 0명\n\n"
            + self.final
        )
        self.approval = Approval(
            self.route, UUID(self.approved["reportId"]), digest, expected
        )
        assert (
            self.approved["body"] == self.final
            and self.approved["facts"] == self.first["facts"]
        )
        self.deny(
            "p", self.path, dict(version=4, body=self.final), 400, "REPORT_LOCKED"
        )
        for role in ("r", "m"):
            self.deny(role, self.path + "/send", dict(version=4), 403, "FORBIDDEN")
        self.change("revoke")
        self.deny(
            "p", self.path + "/send", dict(version=4), 400, "RECIPIENT_UNAVAILABLE"
        )
        self.change("restore")
        self.empty()
        self.after_approval = clock.SystemClock().now()
        self.sample()

    def change(self, kind):
        if kind == "address":
            self.mail.routes[self.route.ref] = self.book[1].address
            return
        changes = {
            "version": "UPDATE recipients SET version=version+1 WHERE org_id=:org AND id=:id",
            "ref": "UPDATE recipients SET secret_ref='local/two' WHERE org_id=:org AND id=:id",
            "user": "UPDATE recipients SET user_id='U1' WHERE org_id=:org AND id=:id",
            "facts": "UPDATE generations SET facts=jsonb_set(facts,'{metrics,active}','0') WHERE org_id=:org AND id=:gen",
            "renderer": "UPDATE generations SET facts=facts-'rendererVersion' WHERE org_id=:org AND id=:gen",
            "body": "UPDATE reports SET body='changed' WHERE org_id=:org AND id=:report",
            "org": "UPDATE organizations SET active=false WHERE id=:org",
        }
        self.damage = kind
        with self.owner.begin() as tx:
            if kind in ("facts", "renderer"):
                self.saved = tx.scalar(
                    text(
                        "SELECT facts::text FROM generations WHERE org_id=:org AND id=:gen"
                    ),
                    dict(org=self.org, gen=self.first["generationId"]),
                )
            if kind in changes:
                assert (
                    tx.execute(
                        text(changes[kind]),
                        dict(
                            org=self.org,
                            id=self.route.recipient,
                            gen=self.first["generationId"],
                            report=self.approval.report,
                        ),
                    ).rowcount
                    == 1
                )
                return
            assert kind in ("revoke", "restore")
            assert (
                tx.execute(
                    text(
                        "UPDATE recipients SET revoked_at=CASE WHEN :revoked THEN now() END WHERE org_id=:org AND id=:id"
                    ),
                    dict(
                        revoked=kind == "revoke", org=self.org, id=self.route.recipient
                    ),
                ).rowcount
                == 1
            )

    def queue(self):
        self.before_queue = clock.SystemClock().now()
        key = str(uuid4())
        args = ("p", self.path + "/send", dict(version=4), 202, key)
        ticket = self.api(*args)
        with unchanged_database():
            assert self.api(*args) == ticket
        self.delivery = "deliveries/" + ticket["deliveryId"]
        self.adapter = TrialEmail(self.approval, UUID(ticket["deliveryId"]), self.mail)
        assert ticket == dict(
            version=5,
            status="APPROVED",
            reportId=self.approved["reportId"],
            deliveryId=self.detail()["id"],
        )
        self.deny("p", self.path + "/send", dict(version=4), 409, "VERSION_CONFLICT")
        self.deny("p", self.path + "/send", dict(version=5), 409, "DELIVERY_EXISTS")
        self.history = ["CLONE", "SUBMIT", "EDIT", "APPROVE", "QUEUE"]
        self.check("APPROVED", "QUEUE")
        assert not self.mail.calls and not self.mail.receipts and not self.mail.inboxes

    def detail(self):
        return self.api("r", self.delivery)

    def check(self, status, last):
        report = self.api("r", self.path)
        assert report["status"] == status and report["version"] == len(self.history)
        assert self.history[-1] == last
        self.actions(self.path, self.history)
        assert self.api("r", self.original) == self.rejected

    def claim(self):
        attempt = worker.claim()
        assert attempt and attempt.delivery_id == self.adapter.delivery
        assert self.detail()["state"] == "SENDING"
        self.check("APPROVED", self.history[-1])
        return attempt

    def race_claim(self):
        barrier = Barrier(2)

        def work(_):
            barrier.wait(timeout=10)
            return worker.claim()

        with ThreadPoolExecutor(2) as pool:
            return list(pool.map(work, range(2)))

    def dispatch(self, attempt):
        result = self.adapter.dispatch(attempt)
        assert result.applied
        # 관찰용 인증과 상세 스키마를 복구한다. 워커 결과는 수정하지 않는다.
        with self.owner.begin() as tx:
            if getattr(self, "damage", None) == "org":
                tx.execute(
                    text("UPDATE organizations SET active=true WHERE id=:org"),
                    dict(org=self.org),
                )
            if hasattr(self, "saved"):
                tx.execute(
                    text(
                        "UPDATE generations SET facts=CAST(:saved AS jsonb) WHERE org_id=:org AND id=:gen"
                    ),
                    dict(
                        org=self.org, gen=self.first["generationId"], saved=self.saved
                    ),
                )
        self.finished = clock.SystemClock().now()
        self.history.append(result.state)
        detail = self.detail()
        assert detail["state"] == detail["attempts"][-1]["outcome"] == result.state
        assert detail["attempts"][-1]["endedAt"]
        assert [a["attemptNo"] for a in detail["attempts"]] == list(
            range(1, attempt.attempt_no + 1)
        )
        assert [a["outcome"] for a in detail["attempts"]] == [
            x for x in self.history if x in ("FAILED", "UNKNOWN", "ACCEPTED")
        ]
        self.check("SENT" if result.state == "ACCEPTED" else "APPROVED", result.state)
        return result

    def run(self):
        return self.dispatch(self.claim())

    def verify_receipt(self):
        detail = self.detail()
        assert detail["state"] == "ACCEPTED"
        (key,) = self.mail.receipts
        assert key == self.adapter.delivery
        ((received, envelope, wire, ref),) = self.mail.inboxes
        assert received == key and self.mail.receipts[key] == (ref, envelope)
        assert envelope == (self.route.address,)
        msg = BytesParser(policy=strict).parsebytes(wire)
        assert msg.get_all("To") == [self.route.address]
        assert set(msg.keys()) == {
            "To",
            "From",
            "Message-ID",
            "Content-Type",
            "Content-Transfer-Encoding",
            "MIME-Version",
        }
        assert msg["Message-ID"] == f"<{key}@example.invalid>"
        assert msg.get_content_charset() == "utf-8"
        assert msg.get_content().replace("\r\n", "\n") == self.approval.message + "\n"
        assert ref == detail["providerRef"]
        with self.owner.connect() as db:
            row = db.execute(
                text("""SELECT d.accepted_at,p.sent_at,t.ended_at,d.provider_ref,t.provider_ref
            FROM deliveries d JOIN reports p ON (p.org_id,p.id)=(d.org_id,d.report_id)
            JOIN delivery_attempts t ON (t.org_id,t.delivery_id)=(d.org_id,d.id)
            WHERE d.org_id=:org AND d.id=:id AND t.outcome='ACCEPTED'"""),
                dict(org=self.org, id=key),
            ).one()
        at = datetime.fromisoformat(detail["acceptedAt"])
        assert tuple(row) == (at, at, at, ref, ref)
        assert datetime.fromisoformat(detail["attempts"][-1]["endedAt"]) == at

    def retry(self):
        version = self.api("p", self.path)["version"]
        path = self.delivery + "/retry"
        for role in ("r", "m"):
            self.deny(role, path, dict(version=version), 403, "FORBIDDEN")
        result = self.api("p", path, dict(version=version), 202)
        assert result["deliveryId"] == str(self.adapter.delivery)
        self.history.append("RETRY")
        self.check("APPROVED", "RETRY")
        assert self.detail()["state"] == "QUEUED"

    def interrupt(self, fault, clock):
        attempt = self.claim()
        clock.advance(seconds=59)
        assert not worker.expire_leases() and worker.claim() is None

        def expire():
            clock.advance(seconds=1)
            assert worker.expire_leases() == 1

        if fault == "stop":
            self.mail.fault = "stop"
            with pytest.raises(SystemExit):
                self.adapter.dispatch(attempt)
            assert self.detail()["state"] == "SENDING"
            expire()
        else:
            self.mail.fault = expire
            result = self.adapter.dispatch(attempt)
            assert not result.applied and result.state == "ACCEPTED"
        self.history.append("UNKNOWN")
        assert self.detail()["errorCode"] == "LEASE_EXPIRED"
        self.check("APPROVED", "UNKNOWN")

    def race(self, role, commands):
        before = effects.snapshot()
        calls = len(self.events), len(self.mail.calls)
        barrier = Barrier(2)
        connections = set()

        def sync(conn, cursor, statement, params, context, many):
            if "FOR UPDATE" in statement.upper() and "REPORTS" in statement.upper():
                pid = conn.connection.driver_connection.info.backend_pid
                if pid in connections:
                    return
                connections.add(pid)
                barrier.wait(timeout=10)

        def request(command):
            path, body = command
            return self.client.post(
                self.root + path,
                headers=self.headers[role] | {"Idempotency-Key": str(uuid4())},
                json=body,
            )

        event.listen(app_db.engine, "before_cursor_execute", sync)
        try:
            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(request, commands))
        finally:
            event.remove(app_db.engine, "before_cursor_execute", sync)
        assert len(connections) == 2
        ok, conflict = sorted(results, key=lambda r: r.status_code)
        assert ok.status_code == 200, [
            (r.status_code, r.json().get("code")) for r in results
        ]
        assert (
            conflict.status_code == 409
            and conflict.json()["code"] == "VERSION_CONFLICT"
        )
        after = effects.snapshot()
        changed = {"reports", "commands", "report_audit_logs"}
        if role == "m":
            changed.add("deliveries")
        assert before.keys() == after.keys()
        assert {t for t in before if before[t] != after[t]} == changed
        for table in changed:
            added = int(table in {"commands", "report_audit_logs"})
            assert after[table][0] == before[table][0] + added
        assert (len(self.events), len(self.mail.calls)) == calls
        return ok.json()

    def race_decision(self):
        result = self.race(
            "p",
            [
                (self.path + "/approve", dict(version=3)),
                (self.path + "/reject", dict(version=3, reason="행동 제안 보완")),
            ],
        )
        assert result["version"] == 4
        return {"APPROVED": "APPROVE", "REJECTED": "REJECT"}[result["status"]]

    def reconciliation_evidence(self, version):
        key = self.adapter.delivery
        envelope = (self.route.address,)
        messages = self.mail.read()
        receipt = self.mail.receipts.get(key)
        refusal = self.mail.non_acceptances.get((key, self.mail.calls.count(key)))
        if receipt and not refusal:
            ref, target = receipt
            expected = Message(
                str(key), ref, self.route.address, self.approval.message + "\n"
            )
            if (
                target == envelope
                and re.fullmatch(r"receipt-[0-9a-f]{32}", ref)
                and messages == (expected,)
                and len(self.mail.receipts) == 1
            ):
                return dict(version=version, outcome="ACCEPTED", evidenceRef=ref)
        if refusal and not self.mail.receipts and not messages:
            ref, target = refusal
            if target == envelope and re.fullmatch(r"offline-[0-9a-f]{32}", ref):
                return dict(version=version, outcome="FAILED", evidenceRef=ref)
        raise ValueError("missing or conflicting provider evidence")

    def reconcile(self):
        detail = self.detail()
        assert detail["state"] == "UNKNOWN" and detail["providerRef"] is None
        with unchanged_database():
            assert worker.run_pending() == 0
        assert len(self.mail.calls) == 1
        self.deny("p", self.delivery + "/retry", dict(version=6), 400, "INVALID_STATE")
        path = self.delivery + "/reconcile"
        self.deny("m", path, dict(version=6, outcome="ACCEPTED"), 422, "INVALID_INPUT")
        body = self.reconciliation_evidence(6)
        self.deny("p", path, body, 403, "FORBIDDEN")
        result = self.race("m", [(path, body)] * 2)
        found = body["outcome"] == "ACCEPTED"
        assert result["version"] == 7
        self.history.append("RECONCILE")
        self.check("SENT" if found else "APPROVED", "RECONCILE")
        now = self.detail()
        assert now["state"] == body["outcome"] and now["attempts"] == detail["attempts"]
        assert now["providerRef"] == (body["evidenceRef"] if found else None)
        assert len(self.mail.calls) == 1 and worker.claim() is None

    def sample(self):
        report = self.api("r", self.path)
        messages = self.mail.read()
        self.samples.append(
            Sample(
                self.batch,
                report["reportId"],
                report["version"],
                clock.SystemClock().now(),
                messages,
            )
        )

    def observe(self):
        self.verify_receipt()
        self.check("SENT", "ACCEPTED")
        assert len(self.events) == 1
        self.sample()
        return self.evaluate(self.samples)

    def evaluate(self, samples):
        """정상 합성 회차의 세 관찰만 대조한다. 실계정 확인 권한은 없다."""
        first, second, last = samples
        if any(
            (s.run, s.report, s.version) != (self.batch, str(self.approval.report), v)
            for s, v in zip(samples, (3, 4, 6), strict=True)
        ):
            raise ValueError("different run or version")
        if not (
            first.at
            <= self.before_approval
            <= self.after_approval
            <= second.at
            <= self.before_queue
            <= self.finished
            <= last.at
            and first.at < second.at < last.at
        ):
            raise ValueError("observation order")
        detail = self.detail()
        expected = Message(
            str(self.adapter.delivery),
            detail["providerRef"],
            self.route.address,
            self.approval.message + "\n",
        )
        if (
            detail["state"] != "ACCEPTED"
            or not detail["providerRef"]
            or first.messages
            or second.messages
            or last.messages != (expected,)
            or self.mail.calls != [self.adapter.delivery]
        ):
            raise ValueError("delivery evidence")
        return dict(
            approved=True,
            requested=True,
            accepted=True,
            received=False,
            match=False,
            end=None,
            localMatch=True,
        )
