"""같은 업무 키를 가진 두 기관의 API·워커·원장 대조."""

import json
import logging
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import psycopg
from app import clock
from main import app
from modules.delivery import worker as delivery
from modules.delivery.adapters import AdapterResult
from modules.generation import worker as generation
from modules.generation.provider import MockLlmProvider, ProviderResponse

from tests.support.orgs import Event, add_batch, make_org, rows
from tests.support.reports import WEEK, add_recipient

from .contract import expected
from .lab import laboratory, login, request
from .matrix import inputs, seed

PERIOD = {"from": "2025-03-01T00:00:00Z", "until": "2025-03-04T00:00:00Z"}


def replacements():
    checked = set()
    with laboratory(app) as lab:
        own, other = seed(lab), seed(lab)
        for name, (r, _) in expected().items():
            if not r.org:
                continue
            keys = [
                ("path", k)
                for k in ("reportId", "generationId", "deliveryId", "batchId")
                if "{" + k + "}" in r.path
            ]
            if "/analytics/" in r.path:
                keys.append(("query", "batchId"))
            elif name in ("audit", "auditSummary", "calls"):
                keys.append(
                    ("query", "generationId" if name == "calls" else "reportId")
                )
            elif name == "generate":
                keys.extend([("body", "batchId"), ("body", "recipientId")])
            role = dict(
                approve="P", reject="P", send="P", retry="P", reconcile="M", calls="M"
            ).get(name, "R")
            for kind, key in keys:
                foreign, _ = inputs(other, name, r, role)
                foreign.update(recipientId=other.recipient)
                if name in ("audit", "auditSummary"):
                    foreign["reportId"] = other.ids["report"]
                results = []
                for value in [foreign[key], str(uuid4())]:
                    assert value
                    values, kw = inputs(own, name, r, role)
                    if kind == "path":
                        values[key] = value
                    else:
                        kw["params" if kind == "query" else "json"][key] = value
                    url = r.path.format(orgId=own.org, **values)
                    results.append(
                        request(lab, r.method, url, 404, name, own.h[role], **kw)
                    )
                assert results[0] == results[1], name
                checked.add(kind)
        user = "only-other"
        with psycopg.connect(lab.url) as db:
            db.execute(
                "UPDATE recipients SET user_id=%s WHERE org_id=%s AND id=%s",
                (user, other.org, other.recipient),
            )
        for s, ids in [(other, [other.recipient]), (own, [])]:
            page = request(
                lab,
                "GET",
                f"/api/v1/orgs/{s.org}/recipients",
                200,
                "recipients",
                s.h["R"],
                params={"userId": user},
            )
            assert [item["id"] for item in page["items"]] == ids
            checked.add("filter")
    return checked


def enqueue(lab, channel, minutes, marker):
    org = make_org()
    h = {
        role: login(lab, user)[0]
        for role, user in zip(
            "RPM", (org.requester, org.approver, "admin"), strict=True
        )
    }
    events = [
        Event("shared", "2025-02-18 09:00", "login", None, None, "session"),
        Event(
            "shared", "2025-02-18 09:05", "lesson_progress", "K1", minutes, "session"
        ),
        Event("shared", f"2025-02-18 09:{minutes}", "logout", None, None, "session"),
        Event(org.id, "2025-01-31 10:00"),
    ]
    batch = add_batch(
        org, events, quarantined=[("INVALID_TIME", "event_time", [4])] * (minutes // 20)
    )
    recipient = add_recipient(org, marker, channel=channel)
    prefix = f"/api/v1/orgs/{org.id}"

    def get(name, path, params=None, role="R"):
        return request(lab, "GET", prefix + path, 200, name, h[role], params=params)

    week = dict(batchId=batch, weekStart=WEEK)
    assert [v["id"] for v in get("batches", "/batches")["items"]] == [batch]
    assert get("batch", "/batches/" + batch)["id"] == batch
    quality = get("quality", f"/batches/{batch}/quality")
    assert quality["total"] == 4 + minutes // 20 and quality["accepted"] == 4
    issues = get("issues", f"/batches/{batch}/issues")["items"]
    assert [i["rowNo"] for i in issues] == list(range(5, 5 + minutes // 20))
    assert [v["userId"] for v in get("risks", "/analytics/risks", week)["items"]] == [
        org.id
    ]
    metrics = get("weekly", "/analytics/weekly", week)["metrics"]
    assert metrics == dict(
        observed=2,
        active=1,
        activeRate=50,
        sessions=1,
        meanMinutes=minutes,
        progressPairs=1,
        meanProgress=minutes,
        watch=0,
        high=1,
        stalled=0,
        riskTotal=1,
    )
    assert get("courses", "/analytics/courses", week)["items"] == [
        dict(courseId="K1", metrics=metrics)
    ]
    assert [v["id"] for v in get("recipients", "/recipients")["items"]] == [recipient]
    body = dict(
        **week,
        kind="ORG_SUMMARY",
        courseId=None,
        recipientId=recipient,
        recipientVersion=1,
    )
    job = request(
        lab, "POST", prefix + "/generations", 202, "generate", h["R"], json=body
    )["id"]
    facts = rows(
        "SELECT facts FROM generations WHERE org_id=%s AND id=%s", org.id, job
    )[0][0]
    assert facts["metrics"] == metrics and facts["batchId"] == batch
    return SimpleNamespace(
        org=org.id,
        h=h,
        get=get,
        job=job,
        facts=facts,
        recipient=recipient,
        marker=marker,
        channel=channel,
        prefix=prefix,
    )


def check_report(s, other):
    report = s.get("report", "/reports/" + s.report)
    assert report["facts"] == s.facts and report["recipientId"] == s.recipient
    assert s.marker in report["body"] and other.marker not in report["body"]
    assert s.get("reports", "/reports")["items"] == [report]
    return report


def approve(lab, s, other):
    job = s.get("generation", "/generations/" + s.job)
    assert job["state"] == "SUCCEEDED"
    s.report = job["reportId"]
    path = "/reports/" + s.report
    check_report(s, other)
    for version, (name, role) in enumerate(
        [("submit", "R"), ("approve", "P"), ("send", "P")], 1
    ):
        res = request(
            lab,
            "POST",
            s.prefix + path + "/" + name,
            202 if name == "send" else 200,
            name,
            s.h[role],
            json={"version": version},
        )
        assert res["version"] == version + 1
    s.delivery = res["deliveryId"]


def verify_output(s, other, payload):
    assert str(payload.delivery_id) == s.delivery and payload.channel == s.channel
    assert payload.target_ref == "mock/" + s.recipient
    assert s.marker in payload.body and other.marker not in payload.body
    assert (
        f"한 번에 공부한 시간 평균 {s.facts['metrics']['meanMinutes']:.2f}분"
        in payload.body
    )
    result = s.get("delivery", "/deliveries/" + s.delivery)
    assert result["reportId"] == s.report and result["state"] == "ACCEPTED"
    assert (
        len(result["attempts"]) == 1 and result["providerRef"] == "local-" + s.channel
    )
    assert check_report(s, other)["status"] == "SENT"
    audits = s.get("audit", "/audit", PERIOD)["items"]
    assert [(a["reportId"], a["version"], a["action"]) for a in reversed(audits)] == [
        (s.report, n, action)
        for n, action in enumerate(
            ["CREATE", "SUBMIT", "APPROVE", "QUEUE", "ACCEPTED"], 1
        )
    ]
    summary = s.get("auditSummary", "/audit/summary", PERIOD)
    assert summary["records"] == 5 and summary["accepted"] == 1
    (call,) = s.get("calls", "/llm-calls", PERIOD, "M")["items"]
    assert call["generationId"] == s.job and call["result"] == "OK"
    assert json.loads(call["safeInput"])["metrics"] == s.facts["metrics"]
    assert s.marker in call["safeOutput"] and other.marker not in call["safeOutput"]
    assert s.get("usage", "/llm-usage", PERIOD, "M")["calls"] == 1
    assert rows(
        """SELECT request_key::text FROM commands WHERE response_body->>'id'=%s""",
        s.job,
    ) == [(call["requestId"],)]
    assert rows(
        "SELECT delivery_id::text,outcome FROM delivery_attempts WHERE org_id=%s", s.org
    ) == [(s.delivery, "ACCEPTED")]


def exercise(caplog, capfd):
    caplog.set_level(logging.INFO)
    with laboratory(app) as lab:
        lab.patch.setattr(
            clock, "CLOCK", clock.FixedClock(datetime(2025, 3, 3, tzinfo=UTC))
        )
        pair = [
            enqueue(lab, "EMAIL", 20, "초록빛"),
            enqueue(lab, "SLACK", 40, "보랏빛"),
        ]
        observed = []

        def generate(facts, *, timeout):
            observed.append(facts)
            marker = {20: "초록빛", 40: "보랏빛"}[facts["metrics"]["meanMinutes"]]
            return ProviderResponse(
                dict(
                    summary=marker + " 학습 기록을 살폈습니다.",
                    observation="학습 흐름을 살펴보세요.",
                    action="복습을 준비해 보세요.",
                ),
                120,
                80,
            )

        model = MockLlmProvider()
        model.generate = generate
        for _ in pair:
            assert generation.run_once(provider=model)
        assert not generation.run_once(provider=model)
        assert sorted(f["metrics"]["meanMinutes"] for f in observed) == [20, 40]
        sinks = {}
        for s, other in (pair, pair[::-1]):
            approve(lab, s, other)
            sink = Mock()
            sink.send.return_value = AdapterResult("ACCEPTED", "local-" + s.channel)
            sinks[s.channel] = sink
        for _ in pair:
            assert delivery.run_once(adapters=sinks)
        assert delivery.run_once(adapters=sinks) is None
        for s, other in (pair, pair[::-1]):
            sink = sinks[s.channel]
            sink.send.assert_called_once()
            verify_output(s, other, sink.send.call_args.args[0])
        logs = caplog.text + "".join(capfd.readouterr())
        for s in pair:
            sensitive = [
                s.marker,
                "mock/" + s.recipient,
                *[h["Authorization"].split()[1] for h in s.h.values()],
            ]
            assert not any(value in logs for value in sensitive)
        assert not lab.calls.called
        return {k: v.send.call_count for k, v in sinks.items()}
