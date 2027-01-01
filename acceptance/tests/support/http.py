"""시험 공용 HTTP 도우미. 로그인 토큰·오류 모양 확인·OpenAPI 응답 대조."""

from functools import cache
from pathlib import Path
from uuid import UUID, uuid4

import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

PASSWORD = "local-demo"
LOGIN = "/api/v1/auth/login"
SPEC = Path("/app/contracts/openapi.yaml")
BASE = "urn:openapi"


def token(client, name: str) -> str:
    body = {"email": f"{name}@example.test", "password": PASSWORD}
    r = client.post(LOGIN, json=body)
    assert r.status_code == 200, r.text
    return r.json()["accessToken"]


def auth(client, name: str, key: bool = False) -> dict[str, str]:
    h = {"Authorization": "Bearer " + token(client, name)}
    if key:
        h["Idempotency-Key"] = str(uuid4())
    return h


def assert_error(response, status: int, code: str, field: str | None = None):
    assert response.status_code == status, response.text
    body = response.json()
    assert body["code"] == code, body
    assert set(body) == {"code", "message", "field", "requestId"}, body
    assert body["field"] == field, body
    assert str(UUID(body["requestId"])) == response.headers["X-Request-Id"]
    return body


@cache
def _spec() -> dict:
    spec = yaml.safe_load(SPEC.read_text(encoding="utf-8"))
    # 고정한 1.0.0 문서에는 제품 계약 3.0.0에서 더한 practice가 없다. 그 차이만 더한다.
    for name in ("Report", "Delivery"):
        schema = spec["components"]["schemas"][name]
        schema["properties"]["practice"] = {"type": "boolean"}
        schema["required"] = [*schema["required"], "practice"]
    return spec


def _operation(operation_id: str) -> dict:
    for item in _spec()["paths"].values():
        for op in item.values():
            if isinstance(op, dict) and op.get("operationId") == operation_id:
                return op
    raise KeyError(operation_id)


def _rewrite(node):
    """문서 안 참조(#/components/...)를 등록한 기준 URI로 바꾼다."""
    if isinstance(node, dict):
        return {
            k: BASE + v if k == "$ref" and v.startswith("#/") else _rewrite(v)
            for k, v in node.items()
        }
    if isinstance(node, list):
        return [_rewrite(v) for v in node]
    return node


@cache
def _registry() -> Registry:
    components = _rewrite({"components": _spec()["components"]})
    resource = Resource.from_contents(components, default_specification=DRAFT202012)
    return Registry().with_resource(BASE, resource)


def assert_contract(response, operation_id: str) -> None:
    """응답 본문을 OpenAPI의 해당 operation·상태 코드 스키마로 검증한다."""
    declared = _operation(operation_id)["responses"].get(str(response.status_code))
    assert declared, f"{operation_id}에 {response.status_code} 응답 없음"
    schema = _rewrite(declared["content"]["application/json"]["schema"])
    validator = Draft202012Validator(
        schema,
        registry=_registry(),
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )
    errors = sorted(validator.iter_errors(response.json()), key=str)
    assert not errors, [e.message for e in errors]
