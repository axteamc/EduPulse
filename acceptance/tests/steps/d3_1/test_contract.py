"""v2 차이 문서의 형식(T2), 노출 금지(G2), 제외 범위(G3)."""

import hashlib

import pytest
from jsonschema import Draft202012Validator
from tests.steps.d3_1 import support

STEPS = {"A5.2", "B4.2", "B5.2", "D2.2"}
OWNERS = {"A", "B", "C", "D"}
REQUESTER = ["REQUESTER"]
REVIEWERS = ["REQUESTER", "APPROVER"]
ALL_ROLES = ["REQUESTER", "APPROVER", "ADMIN"]
ADDED = {
    ("get", "/orgs/{orgId}/assignments"): ("D", "A5.2", ALL_ROLES),
    ("get", "/orgs/{orgId}/home"): ("D", "D2.2", REVIEWERS),
    ("get", "/orgs/{orgId}/analytics/lessons"): ("A", "A5.2", ALL_ROLES),
    ("get", "/orgs/{orgId}/questions"): ("B", "B4.2", REQUESTER),
    ("get", "/orgs/{orgId}/support"): ("C", "B5.2", REVIEWERS),
}
CHANGED = {
    ("post", "/orgs/{orgId}/batches"): ("A", "A5.2", REQUESTER),
    ("post", "/orgs/{orgId}/generations"): ("B", "B4.2", REQUESTER),
    ("get", "/orgs/{orgId}/reports"): ("B", "B4.2", ALL_ROLES),
    ("post", "/orgs/{orgId}/reports/{reportId}/approve"): ("B", "B5.2", ["APPROVER"]),
}
PERSONAL = {"name", "learnerName", "email", "phone", "contact", "accountId"}


def properties(spec, name):
    """스키마와 참조로 닿는 모든 항목 이름."""

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.get("properties", {}).items():
                yield key
                yield from walk(value)
            for key in ("items", "if", "then", "else"):
                yield from walk(node.get(key))
            for key in ("anyOf", "oneOf", "allOf"):
                for value in node.get(key, []):
                    yield from walk(value)

    schemas = spec["components"]["schemas"]
    return {
        key for each in support.reachable(spec, name) for key in walk(schemas[each])
    }


def objects(node):
    """항목을 선언한 객체 스키마. 조건문(if·then·else)은 덧붙인 제약이라 뺀다."""
    if isinstance(node, dict):
        if node.get("type") == "object":
            yield node
        for key, value in node.items():
            if key not in {"if", "then", "else"}:
                yield from objects(value)
    elif isinstance(node, list):
        for value in node:
            yield from objects(value)


def test_t2_current_contract_is_untouched():
    for name, digest in (
        (
            "openapi.yaml",
            "c1a3694e379e9324caea194df3c459e5c7f51538a5a47f1e8f4a196ab131f156",
        ),
        (
            "schema.sql",
            "daf53b2b704a4455223c93a7fd3298f5a486381a2bc11c0af3b39e06ac23ebe3",
        ),
    ):
        raw = (support.CONTRACTS / name).read_text(encoding="utf-8")
        assert hashlib.sha256(raw.encode()).hexdigest() == digest


def test_t2_merged_document_is_valid():
    spec, before = support.merged(), dict(support.operations(support.current()))
    after = dict(support.operations(spec))
    assert spec["openapi"].startswith("3.1")
    assert set(after) == set(before) | set(ADDED)
    names = [op["operationId"] for op in after.values()]
    assert len(names) == len(set(names))
    for key in before:
        assert after[key]["operationId"] == before[key]["operationId"]
    schemas = spec["components"]["schemas"]
    assert {ref for ref in support.refs(spec)} <= {
        "#/components/schemas/" + name for name in schemas
    }
    for name, schema in schemas.items():
        Draft202012Validator.check_schema(schema)
        assert schema, name
    for (_, path), op in after.items():
        given = {p["name"] for p in op.get("parameters", []) if p["in"] == "path"}
        assert given == {part[1:-1] for part in path.split("/") if part[:1] == "{"}
        assert any(code.startswith("2") for code in op["responses"])


def test_t2_every_change_has_step_and_owner():
    found = dict(support.operations(support.changes()))
    assert set(found) == set(ADDED) | set(CHANGED)
    for key, (owner, step, roles) in (ADDED | CHANGED).items():
        op = found[key]
        assert (op["x-owner"], op["x-step"]) == (owner, step), key
        assert op["x-roles"] == roles, key
    for name, schema in support.changes()["components"]["schemas"].items():
        assert schema["x-owner"] in OWNERS, name
        assert schema["x-step"] in STEPS, name


def test_t2_error_codes_are_declared():
    found = set()
    for _, op in support.operations(support.changes()):
        for error in op.get("x-errors", []):
            assert str(error["status"]) in op["responses"], error
            assert error["when"], error
            found.add((error["status"], error["code"]))
    assert found == {
        (404, "NOT_FOUND"),
        (403, "FORBIDDEN"),
        (422, "NO_SELECTED_LESSON"),
        (409, "SUPPORT_EXISTS"),
        (422, "SUPPORT_EXCLUDED"),
        (409, "SELF_RECIPIENT"),
    }
    assert set(support.changes()["x-delivery-errors"]) == {
        "SUPPORT_COMPLETED",
        "SUPPORT_RETURNED",
        "SUPPORT_ENDED",
    }


@pytest.mark.parametrize(
    "name, hidden",
    [
        ("QuestionPage", PERSONAL | {"userId", "learnerId", "maskedLabel"}),
        ("LessonReport", PERSONAL - {"name"} | {"userId", "learnerId"}),
        (
            "SupportPage",
            PERSONAL | {"otherCourseId", "otherCourse", "courseTitle", "maskedLabel"},
        ),
        ("Home", PERSONAL | {"userId", "learnerId"}),
        ("Recipient", {"accountId", "account_id", "email"}),
    ],
)
def test_g2_responses_hide_identity(name, hidden):
    assert properties(support.merged(), name).isdisjoint(hidden)


def test_g2_other_course_is_only_a_flag():
    item = support.changes()["components"]["schemas"]["SupportItem"]
    assert item["properties"]["otherCourseActive"] == {"type": "boolean"}
    others = {key for key in item["properties"] if key.startswith("other")}
    assert others == {"otherCourseActive"}


def test_g2_unknown_fields_are_rejected():
    for name, schema in support.changes()["components"]["schemas"].items():
        for node in objects(schema):
            assert node["additionalProperties"] is False, name
    checked = 0
    for example in support.examples().values():
        if "after" not in example:
            continue
        value, name = example["after"], example["schema"]
        assert support.errors(support.merged(), name, value | {"learnerName": "가"})
        for item in value.get("items", []):
            broken = value | {"items": [item | {"email": "u@example.test"}]}
            assert support.errors(support.merged(), name, broken)
            checked += 1
    assert checked >= 4


def test_g3_excluded_scope_is_absent():
    for name in ("openapi-v2.yaml", "examples/v2.json"):
        text = (support.CONTRACTS / name).read_text(encoding="utf-8")
        for word in ("LEARNING_CARD", "findings", "suggestions", "AI-1"):
            assert word not in text, (name, word)
    upload = support.changes()["components"]["schemas"]["Upload"]["properties"]
    assert set(upload) == {
        "file",
        "from",
        "until",
        "unit",
        "source",
        "courses",
        "eventLessons",
        "quizResults",
        "questions",
        "enrollments",
        "roster",
    }
    sent = support.examples()["upload"]["after"]
    for extra in ("truth", "assignments"):
        assert support.errors(support.merged(), "Upload", sent | {extra: "x"})
