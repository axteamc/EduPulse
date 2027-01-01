"""D0.4 관문 시험(적대적 리뷰). 구현이 주장한 공통 오류 모양·커서 거절·롤백·검사 순서를 깨뜨려 본다."""

import pytest
from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import cursor
from app.db import engine, transaction
from app.deps import org_scope
from app.errors import DomainError
from app.factory import create_app
from core.ports import Scope
from tests.support.http import assert_error, auth

gate = APIRouter()


@gate.post("/api/v1/orgs/{orgId}/gate-write")
def gate_write(fail: bool, scope: Scope = Depends(org_scope("REQUESTER"))):
    with transaction() as db:
        db.execute(
            text(
                "INSERT INTO commands (actor_id,request_key,operation,input_hash,"
                "expires_at) VALUES (:a,:k,'gate',:h,now()+interval '1 day')"
            ),
            {"a": scope.actor.id, "k": scope.requestId, "h": "0" * 64},
        )
        if fail:
            raise RuntimeError("boom after write")
    return {"ok": True}


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app([gate]), raise_server_exceptions=False) as c:
        yield c


def _rows(key: str) -> int:
    with engine.connect() as db:
        return db.scalar(
            text("select count(*) from commands where request_key=:k"), {"k": key}
        )


def test_gate_unknown_route_uses_error_shape(client):
    """코드 작성 규칙 §4.1: 오류 응답 모양은 하나다. 라우터가 낸 404·405도 Error여야 한다."""
    assert_error(client.get("/api/v1/no-such-route"), 404, "NOT_FOUND")


def test_gate_method_not_allowed_uses_error_shape(client):
    r = client.delete("/api/v1/me")
    assert r.status_code == 405, r.text
    assert set(r.json()) == {"code", "message", "field", "requestId"}, r.text


def test_gate_cursor_non_ascii_signature_is_422():
    """쿼리로 들어온 커서의 서명 부분에 비ASCII가 있으면 422 INVALID_CURSOR여야 한다(500 아님)."""
    token = cursor.encode("batches", "O1", {}, ["x"])
    head = token.partition(".")[0]
    with pytest.raises(DomainError) as caught:
        cursor.decode(head + ".\u00e9", "batches", "O1", {})
    assert (caught.value.status, caught.value.code) == (422, "INVALID_CURSOR")


def test_gate_unexpected_error_rolls_back_write(client):
    """명세 표 '예상 못 한 예외 → 트랜잭션 롤백'. 같은 경로가 실패 없이는 행을 남기는지도 함께 본다."""
    ok = auth(client, "r1", key=True)
    r = client.post("/api/v1/orgs/O1/gate-write?fail=false", headers=ok)
    assert r.status_code == 200, r.text
    assert _rows(ok["Idempotency-Key"]) == 1
    bad = auth(client, "r1", key=True)
    r = client.post("/api/v1/orgs/O1/gate-write?fail=true", headers=bad)
    assert_error(r, 500, "INTERNAL_ERROR")
    assert r.headers["X-Request-Id"] == bad["Idempotency-Key"]
    assert _rows(bad["Idempotency-Key"]) == 0
    with engine.begin() as db:
        db.execute(
            text("delete from commands where request_key=:k"),
            {"k": ok["Idempotency-Key"]},
        )


def test_gate_auth_before_body_and_key_validation():
    """main.py 조립 후 D0 표본 경로: 토큰 없으면 본문·키 오류보다 401이 먼저다(PROJECT §4.1)."""
    import main

    c = TestClient(main.app)
    r = c.post("/_d0/orgs/O1/tickets", json={"bogus": 1})
    assert_error(r, 401, "INVALID_TOKEN")
    h = auth(c, "r2")  # 키 없음 + 타 기관 → 404가 422보다 먼저
    r = c.post("/_d0/orgs/O1/tickets", headers=h, json={"bogus": 1})
    assert_error(r, 404, "NOT_FOUND")


def test_gate_auth_before_path_validation(client):
    """경로 orgId 형식 오류(129자)라도 토큰이 없으면 401이 먼저인지 본다(인증→기관 순서)."""
    r = client.post("/api/v1/orgs/" + "O" * 129 + "/gate-write?fail=false")
    assert_error(r, 401, "INVALID_TOKEN")
