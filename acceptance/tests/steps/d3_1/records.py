"""이행 전후 시험에 넣을 최소 기록. 모든 값은 합성이다."""

import hashlib
import json
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

from core.ports import approval_digest
from tests.steps.d3_1.support import insert

NOW = datetime(2025, 3, 3, tzinfo=UTC)
WEEK = date(2025, 2, 24)
RENDERER = "r1"


def uid(name: str) -> UUID:
    return UUID(hashlib.md5(name.encode(), usedforsecurity=False).hexdigest())


def base(db) -> None:
    """기관 둘과 기관마다 교육자 둘·승인자 하나·배치 하나·수신처 둘."""
    for org in ("O1", "O2"):
        insert(db, "organizations", id=org, name=org)
        for who, role in (("r", "REQUESTER"), ("s", "REQUESTER"), ("p", "APPROVER")):
            insert(
                db,
                "accounts",
                id=uid(org + who),
                org_id=org,
                email=f"{org}{who}@example.test",
                password_hash="x",
                role=role,
            )
        batch(db, org)
        for label, learner in (("personal", "U1"), ("group", None)):
            insert(
                db,
                "recipients",
                org_id=org,
                id=uid(org + label),
                user_id=learner,
                channel="EMAIL",
                masked_label=label,
                secret_ref=f"mock/{org}/{label}",
                version=1,
                active=True,
            )


def batch(db, org="O1", **extra) -> None:
    values = {
        "org_id": org,
        "id": uid(org + "batch"),
        "creator_id": uid(org + "r"),
        "file_hash": "a" * 64,
        "date_from": date(2025, 2, 3),
        "date_until": date(2025, 3, 3),
        "unit": "PERCENT",
        "rule_version": "v1",
        "state": "SUCCEEDED",
    }
    insert(db, "batches", **values | extra)


def generation(db, label="personal", author="r", **extra) -> UUID:
    found = uuid4()
    values = {
        "org_id": "O1",
        "id": found,
        "batch_id": uid("O1batch"),
        "creator_id": uid("O1" + author),
        "week_start": WEEK,
        "course_id": "C1",
        "recipient_id": uid("O1" + label),
        "recipient_version": 1,
        "facts": json.dumps({"rendererVersion": RENDERER, "label": label}),
        "metric_version": "v1",
        "state": "SUCCEEDED",
    }
    insert(db, "generations", **values | extra)
    return found


def report(db, source, label="personal", author="r", **extra) -> UUID:
    found = uuid4()
    values = {
        "org_id": "O1",
        "id": found,
        "generation_id": source,
        "author_id": uid("O1" + author),
        "week_start": WEEK,
        "course_id": "C1",
        "recipient_id": uid("O1" + label),
        "recipient_version": 1,
        "status": "DRAFT",
        "version": 1,
        "body": "합성 본문",
    }
    insert(db, "reports", **values | extra)
    return found


def call(db, **extra) -> UUID:
    found = uuid4()
    values = {
        "org_id": "O1",
        "id": found,
        "request_id": uuid4(),
        "provider": "mock",
        "model": "mock",
        "template_version": "t1",
        "prompt_digest": "b" * 64,
        "safe_input": "입력",
        "started_at": NOW,
        "result": "OK",
    }
    insert(db, "llm_call_logs", **values | extra)
    return found


def digest(facts: dict, label: str, body="합성 본문") -> str:
    return approval_digest(
        {
            "body": body,
            "facts": facts,
            "channel": "EMAIL",
            "recipientId": str(uid("O1" + label)),
            "recipientVersion": 1,
            "rendererVersion": RENDERER,
        }
    )


def course(db, org="O1", name="C1", lessons=("L1", "L2")) -> None:
    """강좌 하나와 차시들. 차시마다 개념 하나(K-차시)를 둔다."""
    key = {"org_id": org, "batch_id": uid(org + "batch")}
    insert(db, "course_catalog", **key, course_id=name, version="1", title="강좌")
    for order, lesson in enumerate(lessons, 1):
        insert(
            db,
            "lessons",
            **key,
            course_id=name,
            lesson_id=lesson,
            position=order,
            title="차시",
            type="THEORY",
            objective="목표",
        )
        insert(
            db,
            "concepts",
            **key,
            lesson_id=lesson,
            concept_id="K-" + lesson,
            name="개념",
        )


def event(db, name="E1", row=1, org="O1") -> None:
    key = {"org_id": org, "batch_id": uid(org + "batch"), "row_no": row}
    insert(db, "import_rows", **key, disposition="ACCEPTED", row_hash=str(row) * 64)
    insert(
        db,
        "events",
        **key,
        event_id=name,
        event_time=NOW,
        event_name="quiz_submit",
        user_id="U1",
        course_id="C1",
        eligible=True,
    )


def question(db, name="Q1", lesson="L1", **extra) -> None:
    values = {
        "org_id": "O1",
        "batch_id": uid("O1batch"),
        "question_id": name,
        "user_id": "U1",
        "course_id": "C1",
        "lesson_id": lesson,
        "asked_at": NOW,
        "safe_text": "기본 생성자는 언제 만들어지나요?",
    }
    insert(db, "questions", **values | extra)


def analysis(db, lesson="L1", **extra) -> UUID:
    found = uuid4()
    values = {
        "org_id": "O1",
        "id": found,
        "batch_id": uid("O1batch"),
        "lesson_id": lesson,
        "state": "SUCCEEDED",
        "input_hash": "c" * 64,
    }
    insert(db, "question_analyses", **values | extra)
    return found


def label(db, source, name="Q1", lesson="L1", kind="CONCEPT", concept="K-L1") -> None:
    insert(
        db,
        "question_labels",
        org_id="O1",
        batch_id=uid("O1batch"),
        question_id=name,
        lesson_id=lesson,
        analysis_id=source,
        label=kind,
        concept_id=concept,
    )
