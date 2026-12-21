from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
import main

from fastapi.testclient import TestClient
from sqlalchemy import text

from main import app, engine

client = TestClient(app)
login = "/api/v1/auth/login"
me = "/api/v1/me"
path = "/_d0/orgs/O1/tickets"
body = {"courseId": "K1", "userId": "U1"}


def credentials(name):
    return {"email": name + "@example.test", "password": "local-demo"}


def headers(name):
    session = client.post(login, json=credentials(name))
    assert session.status_code == 200
    token = session.json()["accessToken"]
    return {"Authorization": f"Bearer {token}", "Idempotency-Key": str(uuid4())}


def error(response, status, code):
    assert response.status_code == status
    data = response.json()
    assert data["code"] == code
    assert str(UUID(data["requestId"])) == response.headers["X-Request-Id"]
    assert set(data) == {"code", "field", "message", "requestId"}


def test_seed():
    with engine.connect() as db:
        assert engine.url.host == "db"
        assert db.scalar(text("show server_version_num"))[:2] == "16"
        assert (
            db.scalar(text("select count(*) from pg_tables where schemaname='public'"))
            == 14
        )
        assert db.scalar(text("select current_database()")) == "edupulse_d0"
        assert db.scalar(text("select current_user")) == "d0_api"
        assert db.scalar(text("select count(*) from accounts")) == 6
        assert db.scalar(text("select count(*) from recipients")) == 6
        rows = db.execute(
            text("select org_id,user_id,course_id from events order by 1,3")
        )
        assert list(rows) == [(o, "U1", k) for o in ("O1", "O2") for k in ("K1", "K2")]


def test_auth():
    error(client.get(me), 401, "INVALID_TOKEN")
    error(client.get(me, headers={"Authorization": "Bearer bad"}), 401, "INVALID_TOKEN")
    for name in ("inactive", "unknown"):
        error(client.post(login, json=credentials(name)), 401, "INVALID_CREDENTIALS")
    assert client.get(me, headers=headers("r2")).json()["orgId"] == "O2"


def test_expired_and_disabled_token():
    with engine.connect() as db:
        for name, offset in [("r1", -1), ("inactive", 60)]:
            uid = db.scalar(
                text("select id from accounts where email=:email"),
                {"email": credentials(name)["email"]},
            )
            now = datetime.now(UTC)
            token = jwt.encode(
                dict(
                    sub=str(uid),
                    iss="edupulse-d0",
                    aud="api",
                    nbf=now - timedelta(minutes=15),
                    exp=now + timedelta(seconds=offset),
                ),
                main.key,
                algorithm="RS256",
            )
            error(
                client.get(me, headers={"Authorization": "Bearer " + token}),
                401,
                "INVALID_TOKEN",
            )


def test_login_limit(monkeypatch):
    monkeypatch.setattr(main, "failures", {})
    monkeypatch.setattr(main, "monotonic", lambda: 10)
    for _ in range(5):
        error(
            client.post(login, json=credentials("r1") | {"password": "wrong"}),
            401,
            "INVALID_CREDENTIALS",
        )
    limited = client.post(login, json=credentials("r1"))
    error(limited, 429, "RATE_LIMITED")
    assert int(limited.headers["Retry-After"]) > 0
    monkeypatch.setattr(main, "monotonic", lambda: 70)
    assert client.post(login, json=credentials("r1")).status_code == 200


def test_expiry_and_in_flight(monkeypatch):
    h = headers("r1")
    actor = client.get(me, headers=h).json()["id"]
    start = datetime.fromisoformat("2025-03-03T00:00:00+09:00")
    monkeypatch.setattr(main, "command_time", lambda: start)
    with engine.begin() as db:
        db.execute(
            text("select pg_advisory_xact_lock(hashtextextended(:name,0))"),
            {"name": actor + "/" + h["Idempotency-Key"]},
        )
        error(client.post(path, headers=h, json=body), 409, "IN_PROGRESS")
    first = client.post(path, headers=h, json=body)
    assert first.status_code == 202
    monkeypatch.setattr(main, "command_time", lambda: start + timedelta(hours=24))
    new = client.post(path, headers=h, json=body)
    assert new.status_code == 202 and new.json() != first.json()


def test_permission_order():
    for name in ("p1", "admin"):
        error(client.post(path, headers=headers(name), json=body), 403, "FORBIDDEN")
    for name in ("p2", "r2"):
        error(client.post(path, headers=headers(name), json=body), 404, "NOT_FOUND")


def test_replay_and_org_swap():
    h = headers("r1")
    key = h["Idempotency-Key"]
    first = client.post(path, headers=h, json=body)
    assert first.status_code == 202
    assert first.headers["X-Request-Id"] == key
    second = client.post(path, headers=h, json=dict(reversed(body.items())))
    assert second.status_code == 202 and second.json() == first.json()
    for org in ("O2", "missing"):
        result = client.post(path.replace("O1", org), headers=h, json=body)
        error(result, 404, "NOT_FOUND")
        assert first.json()["id"] not in result.text
    error(
        client.post(path, headers=h, json=body | {"courseId": "K2"}), 409, "KEY_REUSED"
    )
    error(
        client.post(path, headers=h, json=body | {"orgId": "O2"}), 422, "INVALID_INPUT"
    )
    other = headers("r2") | {"Idempotency-Key": key}
    result = client.post(path.replace("O1", "O2"), headers=other, json=body)
    assert result.status_code == 202 and result.json() != first.json()
    with engine.connect() as db:
        assert (
            db.scalar(
                text("select count(*) from commands where request_key=:k"), {"k": key}
            )
            == 2
        )


def test_production_mode_refused():
    """D0.1-G3: 로컬 전용 모의 서버는 운영 모드에서 시작하지 않는다."""
    import subprocess
    import sys

    env = {"D0_MODE": "production", "PATH": "/usr/local/bin:/usr/bin:/bin"}
    result = subprocess.run(
        [sys.executable, "-c", "import main"], env=env, capture_output=True, text=True
    )
    assert result.returncode != 0
    assert "Local D0 only" in result.stderr
