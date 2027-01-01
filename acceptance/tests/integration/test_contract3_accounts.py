"""제품 계약 3.0.0의 계정·가입·시연 DB: 정지와 신청의 구분, 대기 상한, 배정 권한, 갱신."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from app import signup

from tests.integration.test_signup import (  # noqa: F401
    FORM,
    URL,
    bearer,
    client,
    login,
    waiting,
)
from tests.support.effects import OWNER_DB, unchanged_database
from tests.support.http import assert_error

ADD = """INSERT INTO accounts (id,org_id,email,password_hash,role,active,pending)
 SELECT %s,%s,%s,password_hash,%s,%s,%s FROM accounts WHERE email='r1@example.test'"""
refused = psycopg.errors.InsufficientPrivilege


def add(email, *, role="REQUESTER", active=False, pending=False):
    key = str(uuid4())
    with psycopg.connect(OWNER_DB) as db:
        db.execute(ADD, (key, "O1", email, role, active, pending))
    return key


def pendings():
    with psycopg.connect(OWNER_DB) as db:
        return db.execute("SELECT count(*) FROM accounts WHERE pending").fetchone()[0]


def test_stopped_account_is_not_a_request(client):  # noqa: F811
    stopped = add("new-stop@example.test")
    admin = bearer(client, "admin")
    assert "new-stop@example.test" not in waiting(client, admin)
    with unchanged_database():
        for action in ("approve", "reject"):
            answer = client.post(f"{URL}/{stopped}/{action}", headers=admin)
            assert_error(answer, 404, "NOT_FOUND")
        assert_error(login(client, "new-stop@example.test"), 401, "INVALID_CREDENTIALS")


@pytest.mark.parametrize(
    "already,same,expected",
    [(99, False, [201, 429]), (99, True, [201, 429]), (98, True, [201, 409])],
)
def test_waiting_limit_holds_under_race(client, monkeypatch, already, same, expected):  # noqa: F811
    with psycopg.connect(OWNER_DB) as db:
        for n in range(already - pendings()):
            db.execute(
                ADD,
                (uuid4(), "O1", f"new-w{n}@example.test", "REQUESTER", False, True),
            )
    barrier = Barrier(2)
    keep = signup.auth.hasher.hash

    def ask(n):
        mail = "new-race@example.test" if same else f"new-race{n}@example.test"
        barrier.wait()
        return client.post(URL, json=FORM | {"email": mail})

    # 해시 시간의 차이로 두 요청이 어긋나지 않게 한다.
    ready = keep(FORM["password"])
    hasher = type("Ready", (), {"hash": lambda self, _: ready})()
    monkeypatch.setattr(signup.auth, "hasher", hasher)
    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(ask, range(2)))
    assert sorted(a.status_code for a in answers) == expected
    assert pendings() == already + 1
    for answer in answers:
        if answer.status_code == 429:
            assert answer.headers["Retry-After"] == "3600"
        if answer.status_code == 409:
            assert_error(answer, 409, "EMAIL_EXISTS", "email")


def test_only_the_email_constraint_is_a_conflict(client, monkeypatch):  # noqa: F811
    taken = add("new-id@example.test", active=True)
    monkeypatch.setattr(signup, "uuid4", lambda: taken)
    with unchanged_database():
        assert_error(client.post(URL, json=FORM), 500, "INTERNAL_ERROR")


def test_email_length_is_checked_before_trimming(client):  # noqa: F811
    tail = "@example.test"
    longest = "new" + "a" * (254 - 3 - len(tail)) + tail
    with unchanged_database():
        answer = client.post(URL, json=FORM | {"email": longest + " "})
        assert_error(answer, 422, "INVALID_INPUT", "email")
    assert client.post(URL, json=FORM | {"email": longest}).status_code == 201


def test_app_role_cannot_touch_stopped_accounts_or_other_assignments(client):  # noqa: F811
    stopped = add("new-s@example.test")
    active = add("new-a@example.test", active=True)
    teacher = add("new-t@example.test", pending=True)
    boss = add("new-b@example.test", role="APPROVER", pending=True)
    put = "INSERT INTO course_assignments (org_id,id,account_id,course_id,start_on,end_on) VALUES ('O1',%s,%s,%s,'2026-01-01',%s)"
    with psycopg.connect(OWNER_DB) as db:
        db.execute("SET ROLE d0_api")
        for statement in (
            "UPDATE accounts SET active=true,pending=false WHERE id=%s",
            "DELETE FROM accounts WHERE id=%s",
        ):
            assert db.execute(statement, (stopped,)).rowcount == 0
        for account, course, end in (
            (stopped, None, None),
            (active, None, None),
            (boss, None, None),
            (teacher, "K1", None),
            (teacher, None, "2027-01-01"),
        ):
            with pytest.raises(refused), db.transaction():
                db.execute(put, (uuid4(), account, course, end))
        for statement in (
            "UPDATE course_assignments SET end_on='2027-01-01'",
            "DELETE FROM course_assignments",
            # 승인은 켜는 것뿐이다. 신청을 정지로 바꾸지 못한다.
            f"UPDATE accounts SET pending=false WHERE id='{teacher}'",
        ):
            with pytest.raises(refused), db.transaction():
                db.execute(statement)
        assert db.execute(put, (uuid4(), teacher, None, None)).rowcount == 1
        db.rollback()
