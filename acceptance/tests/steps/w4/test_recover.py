"""T2 확정 실패 재시도와 결과 불명 대사."""

import re

import pytest
from playwright.sync_api import expect

from tests.support.orgs import rows
from tests.support.reports import change_recipient
from tests.support.w3 import confirm, report_link, sign_in, sign_out
from tests.support.w4 import (
    RECONCILE,
    add_attempts,
    admin_at,
    audits,
    box,
    call,
    confirm_delivery,
    confirm_refused,
    expect_state,
    failed,
    press,
    record,
    result,
    step,
    stored,
    unknown,
)

FAILED = "보내지 못했어요."
UNKNOWN = "도착했는지 알 수 없어요. 두 번 가지 않도록 자동으로 다시 보내지 않아요."
ACCEPT = "도착했어요"
REJECT = "도착하지 않았어요"


def evidence(page):
    return box(page).get_by_role("textbox", name=re.compile("확인 번호"))


def open_unknown(page, desk):
    """관리자는 이력의 안내에서 대사할 리포트로 간다."""
    admin_at(page, desk.org, "/history")
    page.get_by_role("link", name="확인하러 가기").click()
    expect(box(page)).to_contain_text(UNKNOWN)


def delivery_of(report):
    return str(rows("SELECT id FROM deliveries WHERE report_id=%s", report)[0][0])


def test_t2_retry_keeps_delivery(page, desk, api):
    report = failed(api, desk)
    before = delivery_of(report)
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    press(page, "다시 보내기").click()
    dialog = page.get_by_role("dialog", name="다시 보낼까요?")
    expect(dialog).to_contain_text("기관 주간 보고 · 기관 메일 · 지금까지 1번 시도")
    expect(dialog).to_contain_text("보낸 뒤에는 취소할 수 없어요.")
    confirm_delivery(page, "다시 보내기", 6)
    expect(result(page)).to_have_text("다시 보내기 시작했어요")
    attempts = box(page).get_by_role("list", name="보낸 기록").get_by_role("listitem")
    expect(attempts).to_have_count(2, timeout=20_000)
    expect(page.get_by_test_id("version")).to_have_text("7번째 저장본")
    expect(press(page, "다시 보내기")).to_contain_text("1번 남음")
    expect(press(page, "다시 보내기")).to_be_enabled()
    assert delivery_of(report) == before
    assert stored(report) == (1, "FAILED", 2, "APPROVED", 7)
    assert audits(report, "RETRY") == 1


def test_t2_three_attempts_close_retry(page, desk, api, no_effects):
    report = failed(api, desk)
    add_attempts(report, 2, 3)
    with no_effects():
        sign_in(page, desk.org.approver, f"/reports?reportId={report}")
        expect(press(page, "다시 보내기")).to_be_disabled()
        expect(press(page, "다시 보내기")).to_have_accessible_description(
            "세 번 모두 시도해서 더 보낼 수 없어요."
        )


def test_t2_changed_recipient_blocks_retry(page, desk, api):
    report = failed(api, desk)
    change_recipient(desk.org, desk.mail)
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    expect(press(page, "다시 보내기")).to_be_disabled()
    expect(press(page, "다시 보내기")).to_have_accessible_description(
        "받는 곳 정보가 바뀌어 보낼 수 없어요."
    )


def test_t2_only_approver_retries(page, desk, api):
    report = failed(api, desk)
    sign_in(page, desk.org.requester, f"/reports?reportId={report}")
    expect(box(page)).to_contain_text("교육 관리자가 다시 보낼 수 있어요.")
    expect(box(page).get_by_role("button")).to_have_count(0)


@pytest.mark.parametrize("role", ["requester", "approver"])
def test_t2_only_admin_reconciles(page, desk, api, role):
    report = unknown(api, desk)
    sign_in(page, getattr(desk.org, role), f"/reports?reportId={report}")
    expect(box(page)).to_contain_text(UNKNOWN)
    expect(box(page)).to_contain_text("시스템 관리자가 도착했는지 확인해야 해요.")
    expect(box(page).get_by_role("button")).to_have_count(0)


def test_t2_reconcile_accepted(page, desk, api, no_effects):
    report = unknown(api, desk)
    asked = record(page, RECONCILE)
    open_unknown(page, desk)
    with no_effects():
        press(page, ACCEPT).click()
        expect(press(page, ACCEPT)).to_have_attribute("aria-expanded", "true")
        expect(evidence(page)).to_be_focused()
        expect(evidence(page)).to_have_accessible_name(
            re.compile("^도착 확인 · 확인 번호")
        )
        expect(press(page, "결과 기록하기")).to_be_disabled()
        evidence(page).fill("   ")
        expect(press(page, "결과 기록하기")).to_be_disabled()
        evidence(page).fill("가" * 129)
        expect(press(page, "결과 기록하기")).to_be_disabled()
        evidence(page).fill(" prov-01 ")
        press(page, "결과 기록하기").click()
        dialog = page.get_by_role("dialog", name="도착한 것으로 기록할까요?")
        expect(dialog).to_contain_text("기관 주간 보고 · 확인 번호 prov-01")
        expect(dialog).to_contain_text(
            "보내기가 끝난 것으로 기록돼요. 되돌릴 수 없어요."
        )
        dialog.get_by_role("button", name="취소").click()
        expect(evidence(page)).to_have_value(" prov-01 ")
    assert asked == []
    press(page, "결과 기록하기").click()
    confirm_delivery(page, "도착 확인", 5)
    expect(result(page)).to_have_text("도착한 것으로 기록했어요")
    expect(step(page)).to_have_text("보냄")
    expect(box(page)).to_contain_text("보냈어요. 받는 사람이 읽었는지는 알 수 없어요.")
    log = page.get_by_role("region", name="이 보고서의 기록")
    expect(log).to_contain_text("prov-01")
    assert stored(report) == (1, "ACCEPTED", 1, "SENT", 5)
    assert audits(report, "RECONCILE") == 1
    outcomes = rows(
        "SELECT outcome FROM delivery_attempts WHERE delivery_id=%s",
        delivery_of(report),
    )
    assert outcomes == [("UNKNOWN",)]
    # 해결한 건은 이력의 안내에서 사라진다.
    log.get_by_role("link", name="모두 보기").click()
    expect(page.locator("main h1")).to_have_text("지난 기록")
    expect(page.get_by_role("link", name="확인하러 가기")).to_have_count(0)


def test_t2_reconcile_failed_reopens_retry(page, desk, api):
    report = unknown(api, desk)
    open_unknown(page, desk)
    press(page, REJECT).click()
    evidence(page).fill("prov-02")
    press(page, "결과 기록하기").click()
    dialog = page.get_by_role("dialog", name="도착하지 않은 것으로 기록할까요?")
    expect(dialog).to_contain_text("실제로 도착했다면 두 번 갈 수 있어요.")
    confirm_delivery(page, "도착하지 않음", 5)
    expect(result(page)).to_have_text("도착하지 않은 것으로 기록했어요")
    expect(box(page)).to_contain_text(FAILED)
    expect(box(page)).to_contain_text("교육 관리자가 다시 보낼 수 있어요.")
    assert stored(report) == (1, "FAILED", 1, "APPROVED", 5)
    sign_out(page)
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    press(page, "다시 보내기").click()
    confirm_delivery(page, "다시 보내기", 6)
    expect(result(page)).to_have_text("다시 보내기 시작했어요")
    expect_state(page, FAILED)
    expect(press(page, "다시 보내기")).to_contain_text("1번 남음", timeout=20_000)
    assert stored(report) == (1, "FAILED", 2, "APPROVED", 7)


def test_t2_second_admin_sees_first_result(page, desk, api, no_effects):
    report = unknown(api, desk)
    open_unknown(page, desk)
    press(page, REJECT).click()
    evidence(page).fill("prov-late")
    press(page, "결과 기록하기").click()
    call(
        *(api, "admin", "POST"),
        f"{desk.org.id}/deliveries/{delivery_of(report)}/reconcile",
        {"version": 4, "outcome": "ACCEPTED", "evidenceRef": "prov-first"},
    )
    with no_effects():
        confirm_refused(page, "도착하지 않음", RECONCILE, 409, "VERSION_CONFLICT")
        expect(box(page).get_by_role("alert")).to_contain_text(
            "다른 곳에서 먼저 바뀌었어요."
        )
        expect(box(page)).to_contain_text("보냈어요.")
        expect(step(page)).to_have_text("보냄")
        expect(evidence(page)).to_have_count(0)
    assert audits(report, "RECONCILE") == 1


def test_t2_evidence_survives_until_sign_out(page, desk, api):
    report = unknown(api, desk)
    open_unknown(page, desk)
    press(page, ACCEPT).click()
    evidence(page).fill("prov-keep")
    page.route(RECONCILE, lambda r: r.abort())
    press(page, "결과 기록하기").click()
    confirm(page, "도착 확인")
    expect(box(page).get_by_role("alert")).to_contain_text("서버에 연결하지 못했어요.")
    expect(evidence(page)).to_have_value("prov-keep")
    page.get_by_role("link", name="보고서 목록").first.click()
    report_link(page, report).click()
    press(page, ACCEPT).click()
    expect(evidence(page)).to_have_value("prov-keep")
    # 만료되면 같은 계정이 돌아왔을 때 남아 있다.
    page.unroute(RECONCILE)
    page.route(RECONCILE, lambda r: r.fulfill(status=401, json={}))
    press(page, "결과 기록하기").click()
    confirm(page, "도착 확인")
    expect(page.get_by_label("비밀번호")).to_be_visible()
    sign_in(page, "admin", None)
    press(page, ACCEPT).click()
    expect(evidence(page)).to_have_value("prov-keep")
    kept = page.evaluate(
        "JSON.stringify([{...localStorage}, {...sessionStorage}, history.state])"
    )
    assert "prov-keep" not in kept
    sign_out(page)
    open_unknown(page, desk)
    press(page, ACCEPT).click()
    expect(evidence(page)).to_have_value("")
    assert stored(report) == (1, "UNKNOWN", 1, "APPROVED", 4)
