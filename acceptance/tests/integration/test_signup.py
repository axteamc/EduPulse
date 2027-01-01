"""시연판 회원가입: 신청 → 관리자 승인 → 로그인. 실제 권한과 정책을 건 DB에서 본다."""

from dataclasses import replace

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import auth, signup, signup_access
from app.factory import create_app
from tests.support.effects import OWNER_DB, unchanged_database

URL = "/api/v1/signups"
FORM = {
    "email": " New@Example.test ",
    "password": "synthetic-pass",
    "orgId": "O1",
    "role": "REQUESTER",
}


# 권한 변경은 pg_class 행을 고친 뒤 표 잠금을 얻는다. 그 사이 자동 ANALYZE가 표를 쥐고 그 행을
# 기다리면 교착된다. 표를 먼저 잠그면 ANALYZE가 물러난다.
LOCK = "LOCK TABLE accounts, course_assignments IN ACCESS EXCLUSIVE MODE"


@pytest.fixture
def client(monkeypatch):
    demo = replace(auth.settings(), mode="demo")
    monkeypatch.setattr(auth, "settings", lambda: demo)
    monkeypatch.setattr(signup, "recent", {})
    monkeypatch.setattr(auth, "failures", {})
    with psycopg.connect(OWNER_DB) as db:
        db.execute(LOCK)
        db.execute(signup_access.GRANT)
    try:
        yield TestClient(create_app([signup.router]))
    finally:
        with psycopg.connect(OWNER_DB) as db:
            db.execute(LOCK)
            db.execute(
                """DELETE FROM course_assignments USING accounts a
                WHERE account_id=a.id AND a.email LIKE 'new%@example.test'"""
            )
            db.execute("DELETE FROM accounts WHERE email LIKE 'new%@example.test'")
            db.execute(signup_access.REVOKE)


def login(client, email, password="local-demo"):
    body = {"email": email, "password": password}
    return client.post("/api/v1/auth/login", json=body)


def bearer(client, who):
    token = login(client, f"{who}@example.test").json()["accessToken"]
    return {"Authorization": "Bearer " + token}


def waiting(client, headers):
    items = client.get(URL, headers=headers).json()["items"]
    return {x["email"]: x for x in items}


def test_signup_approve_login(client):
    # 전체 회귀에서는 다른 시험이 만든 기관도 남아 있다.
    with psycopg.connect(OWNER_DB) as db:
        rows = db.execute("SELECT id,name FROM organizations WHERE active ORDER BY id")
        active = [{"id": i, "name": n} for i, n in rows.fetchall()]
    assert {"id": "O1", "name": "One"} in active
    assert client.get(URL + "/organizations").json()["items"] == active
    done = client.post(URL, json=FORM)
    assert (done.status_code, done.json()) == (201, {"state": "PENDING"})

    before = login(client, "new@example.test", FORM["password"])
    assert (before.status_code, before.json()["code"]) == (403, "ACCOUNT_PENDING")
    wrong = login(client, "new@example.test", "wrong-password")
    assert (wrong.status_code, wrong.json()["code"]) == (401, "INVALID_CREDENTIALS")

    admin = bearer(client, "admin")
    item = waiting(client, admin)["new@example.test"]
    assert item == {
        "id": item["id"],
        "email": "new@example.test",
        "orgId": "O1",
        "role": "REQUESTER",
    }
    path = f"{URL}/{item['id']}/approve"
    assert client.post(path, headers=admin).status_code == 200
    after = login(client, "new@example.test", FORM["password"])
    assert after.status_code == 200
    assert after.json()["account"]["orgId"] == "O1"
    # 이미 쓰는 계정은 다시 처리하거나 지울 수 없다.
    with unchanged_database():
        for action in ("approve", "reject"):
            again = client.post(f"{URL}/{item['id']}/{action}", headers=admin)
            assert again.status_code == 404


def test_inactive_organization_is_closed(client):
    with psycopg.connect(OWNER_DB) as db:
        db.execute("INSERT INTO organizations VALUES ('OX-closed','Closed',false)")
    try:
        items = client.get(URL + "/organizations").json()["items"]
        assert "OX-closed" not in {x["id"] for x in items}
        with unchanged_database():
            result = client.post(URL, json=FORM | {"orgId": "OX-closed"})
        assert result.status_code == 422
    finally:
        with psycopg.connect(OWNER_DB) as db:
            db.execute("DELETE FROM organizations WHERE id='OX-closed'")


def test_reject_allows_new_request(client):
    assert client.post(URL, json=FORM).status_code == 201
    admin = bearer(client, "admin")
    item = waiting(client, admin)["new@example.test"]
    assert client.post(f"{URL}/{item['id']}/reject", headers=admin).status_code == 200
    assert login(client, "new@example.test", FORM["password"]).status_code == 401
    assert client.post(URL, json=FORM).status_code == 201


@pytest.mark.parametrize(
    "change,status,code",
    [
        ({"role": "ADMIN"}, 422, "INVALID_INPUT"),
        ({"orgId": "O9"}, 422, "INVALID_INPUT"),
        ({"password": "short"}, 422, "INVALID_INPUT"),
        ({"email": "no-at-sign"}, 422, "INVALID_INPUT"),
        ({"active": True}, 422, "INVALID_INPUT"),
        ({"email": "R1@example.test"}, 409, "EMAIL_EXISTS"),
    ],
)
def test_refused_request_changes_nothing(client, change, status, code):
    with unchanged_database():
        result = client.post(URL, json=FORM | change)
    assert (result.status_code, result.json()["code"]) == (status, code)


def test_only_admin_decides(client):
    assert client.post(URL, json=FORM).status_code == 201
    item = waiting(client, bearer(client, "admin"))["new@example.test"]
    staff = [bearer(client, who) for who in ("r1", "p1")]
    with unchanged_database():
        for headers, status in [({}, 401), *((h, 403) for h in staff)]:
            assert client.get(URL, headers=headers).status_code == status
            for action in ("approve", "reject"):
                path = f"{URL}/{item['id']}/{action}"
                assert client.post(path, headers=headers).status_code == status


def test_request_limits(client, monkeypatch):
    with unchanged_database():
        codes = [
            client.post(URL, json=FORM | {"orgId": "O9"}).status_code for _ in range(6)
        ]
    assert codes == [422] * 5 + [429]
    monkeypatch.setattr(signup, "recent", {})
    monkeypatch.setattr(signup, "MAX_WAITING", 1)
    # 정지한 시드 계정은 신청으로 세지 않는다.
    assert client.post(URL, json=FORM).status_code == 201
    with unchanged_database():
        again = client.post(URL, json=FORM | {"email": "new2@example.test"})
    assert (again.status_code, again.headers["Retry-After"]) == (429, "3600")


def test_database_policy_blocks_other_changes(client):
    """앱 코드가 잘못돼도 앱 역할로는 쓰는 계정과 관리자를 바꾸지 못한다."""
    refused = psycopg.errors.InsufficientPrivilege
    with psycopg.connect(OWNER_DB) as db:
        db.execute("SET ROLE d0_api")
        for statement in (
            "UPDATE accounts SET active=false WHERE active",
            "DELETE FROM accounts WHERE active",
        ):
            assert db.execute(statement).rowcount == 0
        for statement in (
            "UPDATE accounts SET role='APPROVER' WHERE NOT active",
            "INSERT INTO accounts SELECT gen_random_uuid(),NULL,'new-a@example.test','x','ADMIN',false",
            "INSERT INTO accounts SELECT gen_random_uuid(),'O1','new-b@example.test','x','REQUESTER',true",
            "INSERT INTO accounts SELECT gen_random_uuid(),'O1','new-c@example.test','x','REQUESTER',false",
        ):
            with pytest.raises(refused), db.transaction():
                db.execute(statement)


def test_responses_are_fixed():
    """응답 모델이 없으면 계정의 다른 열이 새어 나갈 수 있다."""
    for route in signup.router.routes:
        assert route.response_model is not None, route.path
        assert route.response_model.model_config["extra"] == "forbid", route.path


def test_absent_outside_demo():
    from main import app

    paths = {route.path for route in app.routes}
    assert not any(path.startswith(URL) for path in paths)
