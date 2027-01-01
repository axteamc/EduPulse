"""이행 성공(T1)과 저장 거부(G1)."""

import json
from uuid import uuid4

import pytest
from psycopg import errors, sql
from tests.steps.d3_1 import records as r
from tests.steps.d3_1.support import count, insert, migrate

NEW_TABLES = {
    "course_assignments",
    "course_catalog",
    "lessons",
    "concepts",
    "event_lessons",
    "quiz_results",
    "questions",
    "enrollments",
    "question_analyses",
    "question_labels",
}
KEY = {"org_id": "O1", "batch_id": r.uid("O1batch")}
SUBJECT = {"kind": "PERSONAL_COACHING", "subject_user_id": "U1"}
IMPROVE = {"kind": "COURSE_IMPROVEMENT"}


def tables(db):
    rows = db.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname=current_schema()"
    )
    return {name for (name,) in rows}


def rejected(db, table, error, action):
    """제약 위반으로 거부되고 행이 늘지 않는다."""
    before = count(db, table)
    with pytest.raises(error):
        action()
    assert count(db, table) == before


def test_t1_migration_keeps_existing_rows(legacy):
    db = legacy
    facts = {}
    for label, course in (("personal", "C1"), ("personal", "C2"), ("group", None)):
        source = r.generation(db, label, course_id=course)
        data = {"rendererVersion": r.RENDERER, "label": label}
        found = r.report(
            db,
            source,
            label,
            course_id=course,
            status="APPROVED",
            approved_by=r.uid("O1p"),
            approved_at=r.NOW,
            approval_hash=r.digest(data, label),
        )
        facts[found] = label
        r.call(db, generation_id=source)
    old = tables(db)
    before = {name: count(db, name) for name in old}
    raw = db.execute("SELECT id, facts::text FROM generations ORDER BY id").fetchall()

    migrate(db)

    assert tables(db) - old == NEW_TABLES
    assert {name: count(db, name) for name in old} == before
    assert {count(db, name) for name in NEW_TABLES} == {0}
    query = "SELECT id, facts::text FROM generations ORDER BY id"
    assert db.execute(query).fetchall() == raw
    rows = db.execute(
        "SELECT r.id, r.kind, g.kind, r.subject_user_id, g.subject_user_id,"
        " r.approval_hash, g.facts FROM reports r"
        " JOIN generations g ON g.org_id=r.org_id AND g.id=r.generation_id"
    ).fetchall()
    assert len(rows) == 3
    for found, kind, source_kind, subject, source_subject, stored, data in rows:
        label = facts[found]
        expected = "PERSONAL_COACHING" if label == "personal" else "ORG_SUMMARY"
        assert (kind, source_kind) == (expected, expected)
        assert (subject, source_subject) == (None, None)
        assert stored == r.digest(data, label)
    for table, column in (
        ("batches", "source"),
        ("batches", "context_hash"),
        ("batches", "names_checked"),
        ("recipients", "account_id"),
        ("llm_call_logs", "analysis_id"),
        ("llm_call_logs", "purged_at"),
    ):
        query_count = sql.SQL("SELECT count({}) FROM {}").format(
            sql.Identifier(column), sql.Identifier(table)
        )
        filled = db.execute(query_count).fetchone()[0]
        assert filled == 0, column


def test_t1_new_records_are_accepted(db):
    r.course(db)
    r.event(db)
    insert(db, "event_lessons", **KEY, event_id="E1", lesson_id="L1")
    insert(
        db,
        "quiz_results",
        **KEY,
        event_id="E1",
        item_id="I1",
        lesson_id="L1",
        concept_id="K-L1",
        correct=False,
    )
    r.question(db)
    r.question(db, "Q2")
    source = r.analysis(db)
    r.label(db, source)
    r.label(db, source, "Q2", kind="OTHER", concept=None)
    enroll = {**KEY, "course_id": "C1", "enrolled_on": r.WEEK}
    insert(db, "enrollments", **enroll, user_id="U1", status="ACTIVE")
    insert(db, "enrollments", **enroll, user_id="U2", status="PAUSED", ended_on=r.WEEK)
    for course in (None, "C1"):
        assign(db, course_id=course)
    kept = r.call(db, analysis_id=source, safe_input="가" * 4000)
    db.execute(
        "UPDATE llm_call_logs SET safe_input=NULL, safe_output=NULL, purged_at=now()"
        " WHERE id=%s",
        [kept],
    )
    row = db.execute(
        "SELECT prompt_digest, result, purged_at IS NOT NULL FROM llm_call_logs"
    ).fetchone()
    assert row == ("b" * 64, "OK", True)
    assert count(db, "course_assignments") == 2
    assert count(db, "question_labels") == 2


def test_t1_same_events_with_new_context_are_another_batch(db):
    """이벤트 파일이 같아도 맥락이 다르면 새 배치, 둘 다 같으면 거부한다."""
    r.batch(db, id=uuid4(), source="SIMULATED", context_hash="d" * 64)
    for context in (None, "d" * 64):
        rejected(
            db,
            "batches",
            errors.UniqueViolation,
            lambda context=context: r.batch(db, id=uuid4(), context_hash=context),
        )
    r.batch(db, id=uuid4(), context_hash="d" * 64, state="FAILED")
    assert count(db, "batches") == 4


def test_t1_kind_separates_reports_and_rejected_can_be_cloned(db):
    improve = r.generation(db, "group", **IMPROVE)
    weekly = r.generation(db, "group", kind="ORG_SUMMARY")
    r.report(db, improve, "group", **IMPROVE)
    r.report(db, weekly, "group", kind="ORG_SUMMARY")

    source = r.generation(db, **SUBJECT)
    first = r.report(
        db, source, **SUBJECT, status="REJECTED", rejection_reason="다시 확인"
    )
    r.report(db, source, **SUBJECT, parent_id=first)
    r.generation(db, **SUBJECT | {"subject_user_id": "U2"})
    assert count(db, "reports") == 4


def assign(db, **extra):
    values = {
        "org_id": "O1",
        "id": uuid4(),
        "account_id": r.uid("O1r"),
        "course_id": "C1",
        "start_on": r.WEEK,
    }
    insert(db, "course_assignments", **values | extra)


def test_g1_assignment_rejections(db):
    assign(db)
    assign(db, course_id=None)
    for error, extra in (
        (errors.ForeignKeyViolation, {"account_id": r.uid("O2r")}),
        (errors.UniqueViolation, {}),
        (errors.UniqueViolation, {"course_id": None}),
        (errors.CheckViolation, {"course_id": "C2", "end_on": "2025-02-23"}),
    ):
        rejected(
            db, "course_assignments", error, lambda extra=extra: assign(db, **extra)
        )


def test_g1_context_from_other_org_or_lesson(db):
    r.course(db)
    r.course(db, "O2", "C9", ("L9",))
    r.event(db)
    fk = errors.ForeignKeyViolation
    link = {**KEY, "event_id": "E1"}
    rejected(
        db,
        "event_lessons",
        fk,
        lambda: insert(db, "event_lessons", **link, lesson_id="L9"),
    )
    insert(db, "event_lessons", **link, lesson_id="L1")
    rejected(
        db,
        "event_lessons",
        errors.UniqueViolation,
        lambda: insert(db, "event_lessons", **link, lesson_id="L2"),
    )
    answer = {**link, "item_id": "I1", "correct": True}
    for lesson, concept in (("L1", "K-L9"), ("L1", "K-L2"), ("L2", "K-L2")):
        rejected(
            db,
            "quiz_results",
            fk,
            lambda lesson=lesson, concept=concept: insert(
                db, "quiz_results", **answer, lesson_id=lesson, concept_id=concept
            ),
        )
    rejected(db, "questions", fk, lambda: r.question(db, lesson="L9"))
    rejected(db, "questions", fk, lambda: r.question(db, course_id="C9"))
    for text in ("", "가" * 501):
        rejected(
            db,
            "questions",
            errors.CheckViolation,
            lambda text=text: r.question(db, safe_text=text),
        )
    for status, ended in (("ACTIVE", r.WEEK), ("ENDED", None), ("PAUSED", None)):
        rejected(
            db,
            "enrollments",
            errors.CheckViolation,
            lambda status=status, ended=ended: insert(
                db,
                "enrollments",
                **KEY,
                user_id="U1",
                course_id="C1",
                enrolled_on=r.WEEK,
                ended_on=ended,
                status=status,
            ),
        )


def test_g1_label_and_concept_must_agree(db):
    r.course(db)
    r.question(db)
    source = r.analysis(db)
    for error, options in (
        (errors.CheckViolation, {"concept": None}),
        (errors.CheckViolation, {"kind": "OTHER"}),
        (errors.CheckViolation, {"kind": "UNCLEAR"}),
        (errors.ForeignKeyViolation, {"concept": "K-L2"}),
        (errors.ForeignKeyViolation, {"lesson": "L2", "concept": "K-L2"}),
    ):
        rejected(
            db,
            "question_labels",
            error,
            lambda options=options: r.label(db, source, **options),
        )
    rejected(
        db,
        "question_labels",
        errors.ForeignKeyViolation,
        lambda: r.label(db, uuid4()),
    )
    r.label(db, source)
    rejected(db, "question_labels", errors.UniqueViolation, lambda: r.label(db, source))


def test_g1_call_has_exactly_one_target(db):
    r.course(db)
    made = r.generation(db, "group", kind="ORG_SUMMARY")
    source = r.analysis(db)
    gone = {"safe_input": None, "purged_at": r.NOW}
    for extra in (
        {},
        {"generation_id": made, "analysis_id": source},
        {"generation_id": made, **gone},
        {"analysis_id": source, "safe_input": None},
        {"analysis_id": source, "purged_at": r.NOW},
        {"analysis_id": source, **gone, "safe_output": "남은 출력"},
    ):
        rejected(
            db,
            "llm_call_logs",
            errors.CheckViolation,
            lambda extra=extra: r.call(db, **extra),
        )


def test_g1_report_must_match_generation(db):
    fk, check = errors.ForeignKeyViolation, errors.CheckViolation
    weekly = r.generation(db, "group", kind="ORG_SUMMARY")
    rejected(db, "reports", fk, lambda: r.report(db, weekly, "group", **IMPROVE))
    coaching = r.generation(db, **SUBJECT)
    other = SUBJECT | {"subject_user_id": "U2"}
    rejected(db, "reports", fk, lambda: r.report(db, coaching, **other))
    for extra in (
        {"kind": "ORG_SUMMARY", "subject_user_id": "U1"},
        {"kind": "COURSE_IMPROVEMENT", "course_id": None},
        {"kind": "LEARNING_CARD"},
    ):
        rejected(
            db,
            "generations",
            check,
            lambda extra=extra: r.generation(db, "group", **extra),
        )
    rejected(
        db, "generations", errors.NotNullViolation, lambda: r.generation(db, "group")
    )


def test_g1_one_coaching_per_learner_and_week(db):
    """N06: 강좌와 작성자가 달라도 같은 학습자의 같은 주 안내는 한 건이다."""
    first = r.generation(db, **SUBJECT)
    r.report(db, first, **SUBJECT)
    other = SUBJECT | {"course_id": "C2", "author": "s"}
    rejected(
        db, "generations", errors.UniqueViolation, lambda: r.generation(db, **other)
    )
    failed = r.generation(db, **other, state="FAILED")
    rejected(
        db, "reports", errors.UniqueViolation, lambda: r.report(db, failed, **other)
    )
    row = db.execute("SELECT count(*) FROM generations WHERE state<>'FAILED'")
    assert row.fetchone()[0] == 1


def test_g1_recipient_account(db):
    def add(**extra):
        values = {
            "org_id": "O1",
            "id": uuid4(),
            "channel": "EMAIL",
            "masked_label": "담당자",
            "secret_ref": json.dumps("mock"),
            "version": 1,
            "active": True,
        }
        insert(db, "recipients", **values | extra)

    own = {"account_id": r.uid("O1p")}
    add(**own)
    rejected(db, "recipients", errors.CheckViolation, lambda: add(**own, user_id="U1"))
    rejected(
        db,
        "recipients",
        errors.ForeignKeyViolation,
        lambda: add(account_id=r.uid("O2p")),
    )
