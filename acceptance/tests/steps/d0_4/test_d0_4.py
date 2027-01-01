"""D0.4 공통 기반 시험. 실제 PostgreSQL과 시드 계정(O1·O2, R·P·M)을 쓴다."""

import subprocess
import sys
from uuid import UUID, uuid4

import pytest
from fastapi import APIRouter, Depends, Query
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict

from app import cursor
from app.deps import Limit, org_scope
from app.errors import DomainError
from app.factory import create_app
from core.ports import Scope
from tests.support.http import assert_error, auth

probe = APIRouter()


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int


@probe.get("/api/v1/orgs/{orgId}/probe")
def read(scope: Scope = Depends(org_scope("REQUESTER", "ADMIN"))):
    return {"orgId": scope.orgId, "role": scope.actor.role}


@probe.post("/api/v1/orgs/{orgId}/probe")
def write(body: Body, scope: Scope = Depends(org_scope("REQUESTER"))):
    return {"requestId": str(scope.requestId)}


@probe.get("/api/v1/orgs/{orgId}/conflict")
def conflict(scope: Scope = Depends(org_scope("REQUESTER"))):
    raise DomainError(409, "VERSION_CONFLICT")


@probe.get("/api/v1/orgs/{orgId}/boom")
def boom(scope: Scope = Depends(org_scope("REQUESTER"))):
    raise RuntimeError("secret-dsn postgres://u:p@db stack detail")


@probe.get("/api/v1/orgs/{orgId}/page")
def page(limit: Limit = 30, q: str | None = Query(None)):
    return {"limit": limit}


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app([probe]), raise_server_exceptions=False) as c:
        yield c


def test_t1_domain_error_shape(client):
    r = client.get("/api/v1/orgs/O1/conflict", headers=auth(client, "r1"))
    assert_error(r, 409, "VERSION_CONFLICT")


def test_t1_unexpected_error_hides_detail(client):
    r = client.get("/api/v1/orgs/O1/boom", headers=auth(client, "r1"))
    body = assert_error(r, 500, "INTERNAL_ERROR")
    for leak in ("secret-dsn", "postgres://", "RuntimeError", "Traceback"):
        assert leak not in r.text
    assert body["message"]


def test_t1_validation_error_shape(client):
    h = auth(client, "r1", key=True)
    r = client.post("/api/v1/orgs/O1/probe", headers=h, json={"version": 1, "x": 1})
    assert_error(r, 422, "INVALID_INPUT", "x")
    r = client.post("/api/v1/orgs/O1/probe", headers=h, json={"version": "one"})
    assert_error(r, 422, "INVALID_INPUT", "version")


def test_t2_auth_org_role_order(client):
    path = "/api/v1/orgs/{}/probe"
    assert_error(client.get(path.format("O1")), 401, "INVALID_TOKEN")
    bad = {"Authorization": "Bearer nope"}
    assert_error(client.get(path.format("O1"), headers=bad), 401, "INVALID_TOKEN")
    r1 = auth(client, "r1")
    other = assert_error(client.get(path.format("O2"), headers=r1), 404, "NOT_FOUND")
    missing = assert_error(
        client.get(path.format("NOPE"), headers=r1), 404, "NOT_FOUND"
    )
    assert other["message"] == missing["message"]
    assert_error(
        client.get(path.format("O1"), headers=auth(client, "p1")), 403, "FORBIDDEN"
    )
    p2 = auth(client, "p2")
    assert_error(client.get(path.format("O1"), headers=p2), 404, "NOT_FOUND")
    assert client.get(path.format("O1"), headers=r1).json() == {
        "orgId": "O1",
        "role": "REQUESTER",
    }


def test_t2_admin_needs_existing_org(client):
    h = auth(client, "admin")
    r = client.get("/api/v1/orgs/O2/probe", headers=h)
    assert r.status_code == 200 and r.json()["orgId"] == "O2"
    assert_error(client.get("/api/v1/orgs/NOPE/probe", headers=h), 404, "NOT_FOUND")


def test_t3_cursor_round_trip_and_tamper():
    last = ["2025-03-01T00:00:00Z", str(uuid4())]
    token = cursor.encode("batches", "O1", {"state": None}, last)
    assert cursor.decode(token, "batches", "O1", {"state": None}) == last
    head, _, sig = token.rpartition(".")
    flipped = sig[:-1] + ("A" if sig[-1] != "A" else "B")
    cases = [
        (head + "." + flipped, "batches", "O1", {"state": None}),
        (token, "batches", "O2", {"state": None}),
        (token, "batches", "O1", {"state": "FAILED"}),
        (token, "reports", "O1", {"state": None}),
        ("garbage", "batches", "O1", {"state": None}),
    ]
    for value, kind, org, filters in cases:
        with pytest.raises(DomainError) as caught:
            cursor.decode(value, kind, org, filters)
        assert (caught.value.status, caught.value.code) == (422, "INVALID_CURSOR")


def test_g1_request_id_follows_idempotency_key(client):
    h = auth(client, "r1", key=True)
    r = client.post("/api/v1/orgs/O1/probe", headers=h, json={"version": 1})
    assert r.status_code == 200
    assert r.headers["X-Request-Id"] == h["Idempotency-Key"]
    assert r.json()["requestId"] == h["Idempotency-Key"]
    got = {
        client.get("/api/v1/orgs/O1/probe", headers=h).headers["X-Request-Id"]
        for _ in range(2)
    }
    assert len(got) == 2 and h["Idempotency-Key"] not in got
    assert all(UUID(x) for x in got)


@pytest.mark.parametrize("value", ["0", "101", "-1", "x"])
def test_g2_limit_bounds(client, value):
    r = client.get("/api/v1/orgs/O1/page", params={"limit": value})
    assert_error(r, 422, "INVALID_INPUT", "limit")


def test_g2_limit_default_and_edges(client):
    assert client.get("/api/v1/orgs/O1/page").json() == {"limit": 30}
    for value in (1, 100):
        r = client.get("/api/v1/orgs/O1/page", params={"limit": value})
        assert r.json() == {"limit": value}


@pytest.mark.parametrize("secret", [None, "local-cursor-secret-not-for-production"])
def test_g3_production_refuses_default_secret(secret):
    env = {
        "D0_MODE": "production",
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "DATABASE_URL": "postgresql+psycopg://u:p@db/edupulse_d0",
    }
    if secret:
        env["CURSOR_SECRET"] = secret
    code = "from app.settings import load; load()"
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True
    )
    assert result.returncode != 0
    assert "CURSOR_SECRET" in result.stderr


def test_g3_production_accepts_explicit_settings():
    env = {
        "D0_MODE": "production",
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "DATABASE_URL": "postgresql+psycopg://u:p@db/edupulse_d0",
        "CURSOR_SECRET": "a-real-secret-from-the-environment",
        "UPLOAD_DIR": "/var/lib/edupulse/uploads",
    }
    code = "from app.settings import load; print(load().mode)"
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "production"
