"""D0.3 공통 인터페이스 시험. 계약 P5 중 현재 구현된 execute_once 범위만 다룬다.

T2(감사 실패 시 전체 롤백)와 T3(A/B/C 독립 실행·운영 설정 가짜 성공 0), G1~G3은
append_audit·ports 구현과 함께 D0.3에서 추가한다. 그 전까지 check.py D0.3은 실패하는 것이 맞다.
"""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text

from main import app, engine

login = "/api/v1/auth/login"
path = "/_d0/orgs/O1/tickets"
body = {"courseId": "K1", "userId": "U1"}


def token():
    with TestClient(app) as c:
        r = c.post(login, json={"email": "r1@example.test", "password": "local-demo"})
    assert r.status_code == 200
    return r.json()["accessToken"]


def test_t1_same_key_twenty_concurrent_single_write():
    key = str(uuid4())
    headers = {"Authorization": "Bearer " + token(), "Idempotency-Key": key}

    def send(_):
        with TestClient(app) as c:
            r = c.post(path, headers=headers, json=body)
            return r.status_code, r.json()

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(send, range(20)))
    accepted = [b for s, b in results if s == 202]
    others = [(s, b.get("code")) for s, b in results if s != 202]
    assert accepted, results
    assert all(b == accepted[0] for b in accepted)
    assert all(o == (409, "IN_PROGRESS") for o in others), others
    with engine.connect() as db:
        rows = db.scalar(
            text("select count(*) from commands where request_key=:k"), {"k": key}
        )
    assert rows == 1


def test_t1_different_body_same_key_conflict():
    headers = {"Authorization": "Bearer " + token(), "Idempotency-Key": str(uuid4())}
    with TestClient(app) as c:
        assert c.post(path, headers=headers, json=body).status_code == 202
        r = c.post(path, headers=headers, json=body | {"courseId": "K2"})
    assert r.status_code == 409
    assert r.json()["code"] == "KEY_REUSED"
