"""D1.1과 DQ1이 같은 실제 앱을 호출한다."""

import re
from types import SimpleNamespace
from unittest.mock import Mock

from main import app
from modules.delivery import worker
from modules.delivery.adapters import AdapterResult

from tests.support.events import row, to_csv, upload_form
from tests.support.orgs import Event, add_batch, make_org, rows
from tests.support.reports import WEEK, add_recipient, add_report

from .contract import ROLES, expected, extract, load
from .lab import laboratory, login, request


def routes():
    registered = [
        (m, r.path)
        for r in app.routes
        if r.path.startswith("/api/v1/")
        for m in r.methods
    ]
    index = {(r.method, r.path): k for k, r in extract(load()).items()}
    assert len(registered) == len(set(registered))
    return {index.get(pair, pair): pair for pair in registered}


def verify_routes(actual):
    wanted = {k: (r.method, r.path) for k, (r, _) in expected().items()}
    assert wanted == actual, (
        wanted.items() - actual.items(),
        actual.items() - wanted.items(),
    )
    return True


def calls():
    return {
        (k, role) for k, (r, _) in expected().items() if r.protected for role in ROLES
    }


def verify_calls(actual):
    assert actual == calls(), (calls() - actual, actual - calls())
    return True


def seed(lab):
    org = make_org()
    batch = add_batch(org, [Event("same", "2025-02-18 09:00")])
    headers = {
        k: login(lab, u)[0]
        for k, u in zip("RPM", (org.requester, org.approver, "admin"), strict=True)
    }

    def report(status):
        return add_report(org, batch, add_recipient(org, "안내"), status=status)

    ids = {
        k: report(s)
        for k, s in dict(
            edit="DRAFT",
            approver="PENDING",
            submit="DRAFT",
            approve="PENDING",
            reject="PENDING",
            clone="REJECTED",
            send="PENDING",
            retry="PENDING",
            reconcile="PENDING",
            report="DRAFT",
        ).items()
    }
    generation = rows(
        "SELECT generation_id FROM reports WHERE org_id=%s AND id=%s",
        org.id,
        ids["report"],
    )[0][0]
    deliveries = {}
    for name, outcome in [
        ("retry", "FAILED"),
        ("reconcile", "UNKNOWN"),
        ("send", None),
    ]:
        url = f"/api/v1/orgs/{org.id}/reports/{ids[name]}"
        request(
            lab,
            "POST",
            url + "/approve",
            200,
            "approve",
            headers["P"],
            json={"version": 1},
        )
        if outcome:
            queued = request(
                lab,
                "POST",
                url + "/send",
                202,
                "send",
                headers["P"],
                json={"version": 2},
            )
            deliveries[name] = queued["deliveryId"]
            sink = Mock()
            sink.send.return_value = AdapterResult(outcome)
            assert worker.run_once(adapters={"EMAIL": sink})
            sink.send.assert_called_once()
    return SimpleNamespace(
        org=org.id,
        h=headers,
        batch=batch,
        ids=ids,
        gen=str(generation),
        deliveries=deliveries,
        recipient=add_recipient(org, "합성"),
    )


def inputs(s, name, r, role):
    key = "approver" if name == "edit" and role == "P" else name
    values = dict(
        batchId=s.batch,
        reportId=s.ids.get(key),
        generationId=s.gen,
        deliveryId=s.deliveries.get(name, s.deliveries["retry"]),
    )
    week = dict(batchId=s.batch, weekStart=WEEK)
    if name == "upload":
        kwargs = upload_form(to_csv([row(s.org)]))
    elif name == "generate":
        kwargs = dict(
            json=dict(
                **week,
                kind="ORG_SUMMARY",
                courseId=None,
                recipientId=s.recipient,
                recipientVersion=1,
            )
        )
    elif r.method != "GET":
        body = {"version": {"retry": 4, "reconcile": 4, "send": 2}.get(name, 1)}
        if name == "edit":
            body["body"] = "학습 계획을 점검해 주세요."
        if name == "reject":
            body["reason"] = "설명을 보완해 주세요."
        if name == "reconcile":
            body.update(outcome="ACCEPTED", evidenceRef="local-proof")
        kwargs = dict(json=body)
    elif "/analytics/" in r.path or name in {"questions", "support"}:
        course = {"courseId": "K1"} if name in {"lessons", "questions"} else {}
        kwargs = dict(params=week | course)
    elif name in {"calls", "usage", "audit", "auditSummary"}:
        kwargs = dict(
            params={"from": "2025-02-01T00:00:00Z", "until": "2025-03-01T00:00:00Z"}
        )
    else:
        kwargs = {}
    return values, kwargs


def transition(s, name, role, res):
    if name == "generate":
        assert rows(
            "SELECT state FROM generations WHERE org_id=%s AND id=%s", s.org, res["id"]
        ) == [("QUEUED",)]
    elif name == "upload":
        assert rows(
            "SELECT state FROM batches WHERE org_id=%s AND id=%s", s.org, res["id"]
        ) == [("QUEUED",)]
    else:
        state = dict(
            edit="DRAFT" if role == "R" else "PENDING",
            submit="PENDING",
            approve="APPROVED",
            reject="REJECTED",
            clone="DRAFT",
            send="APPROVED",
            retry="APPROVED",
            reconcile="SENT",
        )[name]
        version = dict(clone=1, send=3, retry=5, reconcile=5).get(name, 2)
        key = "approver" if name == "edit" and role == "P" else name
        if name != "clone":
            assert res["reportId"] == s.ids[key]
        assert (res["status"], res["version"]) == (state, version)
        assert rows(
            "SELECT status,version FROM reports WHERE org_id=%s AND id=%s",
            s.org,
            res["reportId"],
        ) == [(state, version)]
        if name in {"send", "retry", "reconcile"}:
            assert rows(
                "SELECT state FROM deliveries WHERE org_id=%s AND report_id=%s",
                s.org,
                res["reportId"],
            ) == [("ACCEPTED" if name == "reconcile" else "QUEUED",)]


def check_matrix():
    verify_routes(routes())
    seen = set()
    anonymous = set()
    denied = set()
    with laboratory(app) as lab:
        s = seed(lab)
        other = make_org()
        tokens = {h["Authorization"]: role for role, h in s.h.items()}
        patterns = [
            (k, r.method, re.compile(re.sub(r"{[^}]+}", "[^/]+", r.path)))
            for k, (r, _) in expected().items()
        ]

        def observe(response):
            req = response.request
            path = req.url.path
            (name,) = [
                k
                for k, m, pattern in patterns
                if m == req.method and pattern.fullmatch(path)
            ]
            role = tokens.get(req.headers.get("Authorization"))
            if role is None:
                anonymous.add(name)
            elif path == "/api/v1/me" or path.startswith(f"/api/v1/orgs/{s.org}/"):
                seen.add((name, role))
            else:
                denied.add((name, role, path.split("/")[4]))

        lab.client.event_hooks["response"].append(observe)
        for name, r in extract(load()).items():
            if not r.protected:
                continue
            values, kw = inputs(s, name, r, "R")
            request(
                lab, r.method, r.path.format(orgId=s.org, **values), 401, name, **kw
            )
            for role, h in s.h.items():
                values, kw = inputs(s, name, r, role)

                def invoke(org, status):
                    return request(
                        lab,
                        r.method,
                        r.path.format(orgId=org, **values),
                        status,
                        name,
                        h,
                        **kw,
                    )

                if r.org:
                    missing = invoke("missing", 404)
                    if role != "M":
                        assert invoke(other.id, 404) == missing
                status = expected()[name][1] if ROLES[role] in r.roles else 403
                result = invoke(s.org, status)
                if r.method != "GET" and status < 300:
                    transition(s, name, role, result)
        assert anonymous == {k for k, (r, _) in expected().items() if r.protected}
        assert denied == {
            (k, role, org)
            for k, (r, _) in expected().items()
            if r.org
            for role in ROLES
            for org in (["missing"] if role == "M" else ["missing", other.id])
        }
    verify_calls(seen)
    return seen
