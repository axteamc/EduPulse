"""이전/새 요청·응답 예시(T3)와 조건부 항목."""

import json
import re

import pytest
from tests.steps.d3_1 import support

STATES = {
    "NO_DATA",
    "NO_LESSON_INFO",
    "SMALL_SAMPLE",
    "SHORT_OBSERVATION",
    "NONE_SELECTED",
    "SELECTED",
}
# 자기 몫을 현행 계약으로 옮긴 Step. 이전 예시 대신 새 예시를 현행 문서와 대조한다.
MOVED = {"A5.2", "B4.2", "B5.2", "D2.2"}


def fails(name, value):
    return support.errors(support.merged(), name, value)


def test_t3_examples_match_their_contract():
    cases = support.examples()
    assert {case["schema"] for case in cases.values()} >= {
        "Upload",
        "Generate",
        "Report",
        "ReportPage",
        "Recipient",
        "Call",
        "AssignmentPage",
        "Home",
        "LessonReport",
        "QuestionPage",
        "SupportPage",
    }
    for name, case in cases.items():
        assert not fails(case["schema"], case["after"]), name
        if case["step"] in MOVED:
            found = support.errors(support.current(), case["schema"], case["after"])
            assert not found, name
        elif case["before"] is None:
            schemas = support.current()["components"]["schemas"]
            assert case["schema"] not in schemas, name
        else:
            found = support.errors(support.current(), case["schema"], case["before"])
            assert not found, name


def test_t3_generate_requires_kind():
    cases = support.examples()
    assert fails("Generate", cases["generate_improvement"]["before"])
    sent = cases["generate_improvement"]["after"]
    assert fails("Generate", sent | {"courseId": None})
    assert fails("Generate", sent | {"kind": "ORG_SUMMARY"})
    assert fails("Generate", sent | {"teacherNote": "가" * 501})
    assert not fails("Generate", sent | {"teacherNote": "가" * 500})


def test_t3_context_files_come_together():
    sent = support.examples()["upload"]["after"]
    context = ("courses", "eventLessons", "quizResults", "questions", "enrollments")
    for name in context:
        assert fails("Upload", {k: v for k, v in sent.items() if k != name}), name
    without = {k: v for k, v in sent.items() if k not in (*context, "roster")}
    assert not fails("Upload", without)
    assert fails("Upload", without | {"roster": "roster.csv"})


def test_t3_lesson_states_and_real_zero():
    schema = support.merged()["components"]["schemas"]["LessonReport"]
    assert set(schema["properties"]["state"]["enum"]) == STATES
    sent = support.examples()["lessons"]["after"]
    lesson = sent["items"][0]
    zero = lesson | {"notAdvanced": {"numerator": 0, "denominator": 24, "rate": 0}}
    empty = lesson | {"notAdvanced": None}
    broken = lesson | {"notAdvanced": {"numerator": 0, "denominator": 0, "rate": 0}}
    assert not fails("LessonReport", sent | {"items": [zero, empty]})
    assert fails("LessonReport", sent | {"items": [broken]})
    assert fails("LessonReport", sent | {"state": "NO_LESSON_INFO"})
    assert fails("LessonReport", sent | {"items": []})
    nothing = sent | {"state": "NO_LESSON_INFO", "items": []}
    assert not fails("LessonReport", nothing)


def test_t3_facts_follow_kind():
    cases = support.examples()
    improve = cases["report_improvement"]["after"]
    coaching = cases["report_coaching"]["after"]
    assert improve["kind"] == "COURSE_IMPROVEMENT"
    assert coaching["kind"] == "PERSONAL_COACHING"
    for report, name in (
        (improve, "lessons"),
        (coaching, "support"),
    ):
        facts = {k: v for k, v in report["facts"].items() if k != name}
        assert fails("Report", report | {"facts": facts}), name
    # 학습자 키는 안내문에만 있다.
    learner = {"personal": coaching["facts"]["personal"]}
    assert learner["personal"]["userId"]
    assert fails("Report", improve | {"facts": improve["facts"] | learner})
    moved = {"support": coaching["facts"]["support"]}
    assert fails("Report", improve | {"facts": improve["facts"] | moved})


def test_t3_report_before_migration_is_still_readable():
    """이행 전 facts에는 새 항목이 없다. 저장된 값을 고치지 않고 그대로 읽는다."""
    old = support.examples()["reports"]["before"]["items"][0]
    assert not {"kind", "source"} & set(old["facts"])
    for kind in ("ORG_SUMMARY", "PERSONAL_COACHING"):
        assert not fails("Report", old | {"kind": kind})
    assert fails("Report", old)


@pytest.mark.parametrize("field", ["safeInput", "purgedAt"])
def test_t3_purged_call_has_no_text(field):
    sent = support.examples()["purged_call"]["after"]
    assert (sent["safeInput"], sent["safeOutput"]) == (None, None)
    assert sent["purgedAt"]
    broken = {"safeInput": "남은 입력", "purgedAt": None}[field]
    assert fails("Call", sent | {field: broken})
    assert fails("Call", sent | {"generationId": sent["analysisId"]})
    assert fails("Call", sent | {"analysisId": None})


def test_t3_examples_have_no_real_identity():
    text = json.dumps(support.examples(), ensure_ascii=False)
    assert not re.search(r"(?<![\w-])0\d{1,2}-\d{3,4}-\d{4}(?![\w-])", text)
    for found in re.findall(r"[\w.+*-]+@[\w.-]+", text):
        assert found.endswith("example.test"), found
    assert "http" not in text


def test_t3_analysis_call_hides_both_bodies_before_purge():
    call = support.examples()["purged_call"]["after"]
    active = call | {"purgedAt": None, "safeInput": ""}
    assert not fails("Call", active)
    assert fails("Call", active | {"safeOutput": "질문 발췌"})
