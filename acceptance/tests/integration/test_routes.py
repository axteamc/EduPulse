"""계약과 기관 경계"""

import hashlib
import re
from pathlib import Path
from uuid import uuid4

import psycopg
import yaml
from core.ports import production_modules
from fastapi.testclient import TestClient
from main import app

from tests.support.effects import OWNER_DB, unchanged_database
from tests.support.http import assert_contract, assert_error, auth

BASE = [
    "login",
    "me",
    "upload",
    "batches",
    "batch",
    "quality",
    "issues",
    "weekly",
    "courses",
    "risks",
    "recipients",
    "generate",
    "generation",
    "reports",
    "report",
    "edit",
    "submit",
    "approve",
    "reject",
    "clone",
    "send",
    "delivery",
    "retry",
    "reconcile",
    "audit",
    "calls",
    "usage",
]


def test_candidate_contract():
    assert production_modules()
    for name, digest in [
        (
            "openapi.yaml",
            "c1a3694e379e9324caea194df3c459e5c7f51538a5a47f1e8f4a196ab131f156",
        ),
        (
            "schema.sql",
            "daf53b2b704a4455223c93a7fd3298f5a486381a2bc11c0af3b39e06ac23ebe3",
        ),
    ]:
        raw = (Path("/app/contracts") / name).read_text(encoding="utf8")
        assert hashlib.sha256(raw.encode()).hexdigest() == digest


def test_routes():
    paths = yaml.safe_load(
        Path("/app/contracts/openapi.yaml").read_text(encoding="utf8")
    )["paths"]
    operations = {
        (method.upper(), "/api/v1" + path): op["operationId"]
        for path, item in paths.items()
        for method, op in item.items()
        if method in {"get", "patch", "post"}
    }
    assert len(operations) == 35
    assert set(operations.values()) == set(BASE) | {
        "diagnostics",
        "diagnosticSummary",
        "auditSummary",
        "assignments",
        "lessons",
        "questions",
        "support",
        "home",
    }
    actual = {
        (method, route.path)
        for route in app.routes
        if route.path.startswith("/api/v1/")
        for method in route.methods
    }
    assert actual == set(operations)
    with TestClient(app) as client:
        other = auth(client, "r2")
        roles = {
            role: auth(client, user)
            for role, user in [
                ("REQUESTER", "r1"),
                ("APPROVER", "p1"),
                ("ADMIN", "admin"),
            ]
        }
        with psycopg.connect(OWNER_DB) as db:
            batch = str(db.execute("SELECT md5('O1')::uuid").fetchone()[0])
        period = {"from": "2025-02-01T00:00:00Z", "until": "2025-02-28T00:00:00Z"}
        week = {"batchId": batch, "weekStart": "2025-02-24"}
        with unchanged_database():
            for (method, path), name in operations.items():
                url = re.sub(
                    r"{[^}]+}",
                    str(uuid4()),
                    path.replace("{orgId}", "O1").replace("{batchId}", batch),
                )
                if name == "login":
                    res = client.post(
                        url,
                        json={"email": "missing@example.test", "password": "unused"},
                    )
                    assert_error(res, 401, "INVALID_CREDENTIALS")
                else:
                    res = client.request(method, url)
                    assert_error(res, 401, "INVALID_TOKEN")
                assert_contract(res, name)
                if "/orgs/" in url:
                    res = client.request(method, url, headers=other)
                    assert_error(res, 404, "NOT_FOUND")
                    assert_contract(res, name)

                if name == "login":
                    response = client.post(
                        url, json={"email": "r1@example.test", "password": "local-demo"}
                    )
                    assert response.status_code == 200
                    assert_contract(response, name)
                    continue
                op = paths[path.removeprefix("/api/v1")][method.lower()]
                params = (
                    period
                    if name in {"calls", "usage", "audit", "auditSummary"}
                    else week
                    if "/analytics/" in path or name in {"questions", "support"}
                    else {}
                )
                if name in {"lessons", "questions"}:
                    params = params | {"courseId": "K1"}
                for role, headers in roles.items():
                    response = client.request(
                        method, url, headers=headers, params=params
                    )
                    if role not in op["x-roles"]:
                        assert_error(response, 403, "FORBIDDEN")
                    elif method != "GET":
                        assert response.status_code == 422, (
                            name,
                            role,
                            response.status_code,
                        )
                        assert response.json()["code"] == "INVALID_INPUT"
                    elif name in {"report", "generation", "delivery"}:
                        assert_error(response, 404, "NOT_FOUND")
                    else:
                        assert response.status_code == 200, (
                            name,
                            role,
                            response.status_code,
                        )
                    assert_contract(response, name)


def test_dq1_live_matrix():
    from tests.hardening.d.isolation.matrix import check_matrix

    assert len(check_matrix()) == 102
