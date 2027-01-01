"""재관문. 지원 제외 경계와 보고서 예시의 식별자를 대조한다."""

from tests.steps.d3_1 import support


def test_gate_recent_learner_is_not_available():
    spec = support.merged()
    item = support.examples()["support"]["after"]["items"][0]
    for days, last in ((7, "2025-02-23"), (6, "2025-02-24")):
        candidate = item | {"lastActive": last, "gapDays": days}
        errors = support.errors(spec, "SupportItem", candidate)
        if days == 7:
            assert not errors
        else:
            assert errors


def test_gate_recent_learner_cannot_be_coaching_evidence():
    spec = support.merged()
    facts = support.examples()["report_coaching"]["after"]["facts"]
    evidence = facts["support"]
    boundary = evidence | {"lastActive": "2025-02-23", "gapDays": 7}
    recent = evidence | {"lastActive": "2025-02-24", "gapDays": 6}
    assert not support.errors(spec, "SupportEvidence", boundary)
    assert support.errors(spec, "SupportEvidence", recent)


def test_gate_report_page_has_distinct_originals():
    items = support.examples()["reports"]["after"]["items"]
    assert {"COURSE_IMPROVEMENT", "ORG_SUMMARY"} <= {item["kind"] for item in items}
    assert len({item["reportId"] for item in items}) == len(items)
    originals = [item for item in items if item["parentId"] is None]
    assert len({item["generationId"] for item in originals}) == len(originals)
