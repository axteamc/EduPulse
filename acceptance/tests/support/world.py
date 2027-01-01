"""B5.2 시험 공용: 기관 하나의 학습 기록, 지원 조회, 안내문 요청·결재·발송."""

import json
from datetime import timedelta
from uuid import uuid4

from app import clock
from modules.delivery import worker as delivery
from modules.generation import api as generation_api
from modules.generation import worker as generation
from modules.generation.provider import MockLlmProvider

from tests.delivery.sinks import MockSink, SinkAdapter
from tests.support.assignments import Caller, execute
from tests.steps.d3_1.support import errors, merged
from tests.support.orgs import Event, add_batch, make_org
from tests.support.reports import add_recipient

WEEK = "2025-02-17"
UNTIL = "2025-02-24"  # 기준 시각 E. 전날은 02-23이다.
IDLE = [Event("U-1", "2025-02-03 10:00")]  # 공백 20일


def reset():
    generation_api.reset_rate_limits()
    generation.run_pending(provider=MockLlmProvider())
    delivery.run_pending(adapters=Mailbox().adapters)


def conforms(name, value):
    """아직 현행 문서로 옮기지 않은 스키마도 v2 차이 문서와 합쳐 대조한다."""
    spec = merged()
    if name == "Report":
        # 고정한 두 문서에는 제품 계약 3.0.0에서 더한 practice가 없다. 그 차이만 더한다.
        assert type(value["practice"]) is bool
        value = {key: item for key, item in value.items() if key != "practice"}
    assert errors(spec, name, value) == []


class Mailbox:
    """외부 호출을 모두 기록하는 모의 수신처."""

    def __init__(self):
        self.sinks = [MockSink(channel) for channel in ("EMAIL", "SLACK")]
        self.adapters = {sink.channel: SinkAdapter(sink) for sink in self.sinks}

    @property
    def calls(self):
        """접수한 글."""
        return [r.wire for sink in self.sinks for r in sink.records]


class Recorder(MockLlmProvider):
    """모델에 보낸 입력을 남긴다."""

    def __init__(self, payload=None):
        super().__init__()
        self.payload, self.seen = payload, []

    def generate(self, safe_facts, *, timeout):
        self.seen.append(safe_facts)
        made = super().generate(safe_facts, timeout=timeout)
        if self.payload is None:
            return made
        return type(made)(self.payload, 1, 1)


class World:
    def __init__(self, client):
        self.client = client
        self.org = make_org()
        self.who = Caller(client, self.org.id, self.org.requester)
        self.boss = Caller(client, self.org.id, self.org.approver)
        self.batch = None

    def save(self, events=(), enrollments=(), **options):
        """이벤트와 (학습자, 강좌, 상태, 등록일) 수강 정보를 한 배치로 저장한다."""
        self.batch = add_batch(self.org, list(events), **{"until": UNTIL} | options)
        for course in sorted({row[1] for row in enrollments}):
            execute(
                "INSERT INTO course_catalog VALUES (%s,%s,%s,'v1',%s)",
                self.org.id, self.batch, course, f"{course}의 이름",
            )  # fmt: skip
        for user, course, status, day in enrollments:
            ended = None if status == "ACTIVE" else day
            execute(
                "INSERT INTO enrollments VALUES (%s,%s,%s,%s,%s,%s,%s)",
                self.org.id, self.batch, user, course, day, ended, status,
            )  # fmt: skip
        return self

    def mail(self, user="U-1", **options):
        return add_recipient(self.org, f"{user} 메일", user=user, **options)

    def support(self, who=None, **params):
        return (who or self.who).get(
            "/support", **{"batchId": self.batch, "weekStart": WEEK} | params
        )

    def rows(self, **params):
        got = self.support(**params)
        assert got.status_code == 200, got.text
        conforms("SupportPage", got.json())
        return got.json()["items"]

    def types(self, **params):
        """(학습자, 강좌) → 유형 또는 제외 사유."""
        return {
            (r["userId"], r["courseId"]): r["type"] or r["excludedReason"]
            for r in self.rows(**params)
        }

    def request(self, recipient, who=None, **changes):
        body = {
            "kind": "PERSONAL_COACHING",
            "batchId": self.batch,
            "weekStart": WEEK,
            "courseId": "K1",
            "recipientId": recipient,
            "recipientVersion": 1,
        }
        return (who or self.who).send("POST", "/generations", body | changes)

    def report(self, recipient, provider=None, **changes):
        """요청하고 워커를 돌려 만들어진 리포트."""
        made = self.request(recipient, **changes)
        assert made.status_code == 202, made.text
        generation.run_pending(provider=provider or Recorder())
        job = self.who.get(f"/generations/{made.json()['id']}").json()
        assert job["state"] == "SUCCEEDED", job
        return self.who.get(f"/reports/{job['reportId']}").json()

    def act(self, report, action, who=None, **body):
        who = who or (self.who if action in ("submit", "clone") else self.boss)
        return who.send(
            "POST",
            f"/reports/{report['reportId']}/{action}",
            {"version": report["version"]} | body,
        )

    def moved(self, report, *actions):
        for action in actions:
            done = self.act(report, action)
            assert done.status_code in (200, 201, 202), done.text
            report = self.who.get(f"/reports/{report['reportId']}").json()
        return report

    def approved(self, recipient, **changes):
        return self.moved(self.report(recipient, **changes), "submit", "approve")

    def sent(self, report, mailbox=None):
        """(발송 상태, 오류 코드, 외부 호출 수)."""
        box = mailbox or Mailbox()
        self.moved(report, "send")
        delivery.run_pending(adapters=box.adapters)
        [(state, code)] = execute(
            "SELECT state,error_code FROM deliveries WHERE org_id=%s AND report_id=%s",
            self.org.id, report["reportId"],
        )  # fmt: skip
        return state, code, len(box.calls)

    def later(self, events, enrollments=(), until="2025-03-03", **options):
        """초안을 만든 뒤 들어온 새 배치. 조회와 요청이 쓰는 배치는 바꾸지 않는다."""
        kept = self.batch
        self.save(events, enrollments, until=until, **options)
        new, self.batch = self.batch, kept
        return new


def counts(org):
    """거부한 요청이 늘리면 안 되는 행 수."""
    return execute(
        """SELECT (SELECT count(*) FROM generations WHERE org_id=%s),
        (SELECT count(*) FROM reports WHERE org_id=%s),
        (SELECT count(*) FROM report_audit_logs WHERE org_id=%s),
        (SELECT count(*) FROM llm_call_logs WHERE org_id=%s)""",
        org.id, org.id, org.id, org.id,
    )[0]  # fmt: skip


def stored(query, *args):
    return execute(query, *args)


def ago(**span):
    return clock.now() - timedelta(**span)


__all__ = ["Event", "json", "uuid4"]
