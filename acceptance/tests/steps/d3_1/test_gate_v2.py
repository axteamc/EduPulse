"""D3.1 관문. 호환용 응답과 역할별 노출 경계를 함께 검증한다."""

from tests.steps.d3_1 import support


def test_gate_legacy_org_report_cannot_carry_learner():
    cases = support.examples()
    old = cases["reports"]["before"]["items"][0]
    learner = cases["report_coaching"]["after"]["facts"]["personal"]
    facts = old["facts"] | {"personal": learner}
    report = old | {"facts": facts, "kind": "PERSONAL_COACHING"}
    spec = support.merged()
    assert not support.errors(spec, "Report", report)
    leaked = report | {"kind": "ORG_SUMMARY"}
    assert support.errors(spec, "ReportPage", {"items": [leaked], "nextCursor": None})


def test_gate_admin_analysis_call_cannot_show_question():
    cases = support.examples()
    call = cases["purged_call"]["after"]
    text = cases["questions"]["after"]["items"][0]["text"]
    active = call | {"purgedAt": None, "safeInput": text}
    page = {"items": [active], "nextCursor": None}
    assert support.errors(support.merged(), "CallPage", page)


def test_gate_recipient_owner_is_exclusive():
    recipient = support.examples()["recipient"]["after"]
    learner = recipient | {"userId": "U1", "linkedAccount": False}
    spec = support.merged()
    assert not support.errors(spec, "Recipient", learner)
    assert support.errors(spec, "Recipient", learner | {"linkedAccount": True})
    assert support.errors(spec, "Recipient", learner | {"channel": "SLACK"})


def test_gate_support_course_plan_depends_on_other_activity():
    support_item = support.examples()["support"]["after"]["items"][0]
    spec = support.merged()
    for kind, active in (("COURSE_PLAN", True), ("RETURN", False)):
        item = support_item | {"type": kind, "otherCourseActive": active}
        assert not support.errors(spec, "SupportItem", item)
        broken = item | {"otherCourseActive": not active}
        assert support.errors(spec, "SupportItem", broken)


def test_gate_coaching_evidence_depends_on_other_activity():
    report = support.examples()["report_coaching"]["after"]
    support_item = report["facts"]["support"]
    spec = support.merged()
    for kind, active in (("COURSE_PLAN", True), ("RETURN", False)):
        item = support_item | {"type": kind, "otherCourseActive": active}
        assert not support.errors(spec, "SupportEvidence", item)
        broken = item | {"otherCourseActive": not active}
        assert support.errors(spec, "SupportEvidence", broken)
