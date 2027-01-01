"""T1 승인본 발송과 결과 확인."""

import pytest
from playwright.sync_api import expect

from tests.support.reports import add_report, change_recipient
from tests.support.w3 import action, body_box, confirm, sign_in
from tests.support.w4 import (
    DELIVERY,
    SEND,
    approved,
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
    wait_state,
)

FAILED = "보내지 못했어요. 받는 곳에 도착하지 않았어요."
QUEUED = "곧 보내요."


@pytest.mark.parametrize("status", ["DRAFT", "PENDING"])
def test_t1_send_is_closed_before_approval(page, desk, status):
    report = add_report(desk.org, desk.batch, desk.mail, status=status, version=2)
    asked = record(page, SEND)
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    expect(press(page, "보내기")).to_be_disabled()
    expect(press(page, "보내기")).to_have_accessible_description(
        "승인한 뒤에 보낼 수 있어요."
    )
    assert asked == []


def test_t1_requester_waits_for_approver(page, desk):
    report = add_report(desk.org, desk.batch, desk.mail, status="APPROVED", version=3)
    sign_in(page, desk.org.requester, f"/reports?reportId={report}")
    expect(box(page)).to_contain_text("교육 관리자가 아직 보내지 않았어요.")
    expect(box(page).get_by_role("button")).to_have_count(0)


def test_t1_cancel_then_send_until_result(page, desk, api, no_effects):
    report = approved(api, desk)
    sign_in(page, desk.org.approver, f"/approvals?reportId={report}")
    dialog = page.get_by_role("dialog", name="보낼까요?")
    with no_effects():
        press(page, "보내기").click()
        expect(dialog).to_contain_text("기관 주간 보고 · 기관 메일")
        expect(dialog).to_contain_text("보낸 뒤에는 취소할 수 없어요.")
        dialog.get_by_role("button", name="취소").click()
        expect(press(page, "보내기")).to_be_focused()
        press(page, "보내기").click()
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
    press(page, "보내기").click()
    confirm_delivery(page, "보내기", 4)
    expect(result(page)).to_have_text("보내기 시작했어요")
    expect(result(page)).to_be_focused()
    expect_state(page, FAILED)
    # 패널·단계·버전·감사 이력이 같이 바뀐다.
    expect(page.get_by_test_id("version")).to_have_text("5번째 저장본")
    expect(step(page)).to_have_text("승인됨")
    log = page.get_by_role("region", name="이 보고서의 기록")
    expect(log.get_by_role("listitem")).to_have_count(3)
    expect(log).to_contain_text("보내기를 눌렀어요")
    expect(log).to_contain_text("보내지 못했어요")
    expect(box(page).get_by_role("list", name="보낸 기록")).to_contain_text("1번째")
    assert stored(report) == (1, "FAILED", 1, "APPROVED", 5)
    assert audits(report, "QUEUE") == 1


def test_t1_double_click_and_lost_response_send_once(page, desk, api):
    report = approved(api, desk)
    keys = []

    def lose(route):
        keys.append(route.request.headers["idempotency-key"])
        if len(keys) == 1:
            route.fetch()
            route.abort()
        else:
            route.continue_()

    page.route(SEND, lose)
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    press(page, "보내기").click()
    page.get_by_role("dialog").get_by_role("button", name="보내기").dblclick()
    expect(box(page).get_by_role("alert")).to_contain_text("서버에 연결하지 못했어요.")
    assert len(keys) == 1
    press(page, "보내기").click()
    confirm_delivery(page, "보내기", 4)
    expect(result(page)).to_have_text("보내기 시작했어요")
    expect_state(page, FAILED)
    assert keys[0] == keys[1]
    assert stored(report) == (1, "FAILED", 1, "APPROVED", 5)
    assert audits(report, "QUEUE") == 1


def test_t1_polling_shows_each_state_then_stops(page, desk, api):
    report = failed(api, desk)
    answer = {"state": "QUEUED"}
    asked = record(page, DELIVERY)

    def waiting(route):
        body = route.fetch().json()
        body |= {"state": answer["state"], "errorCode": None, "attempts": []}
        route.fulfill(json=body)

    page.route(DELIVERY, waiting)
    page.clock.install()
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    expect(box(page)).to_contain_text(QUEUED)
    expect(box(page).get_by_role("button")).to_have_count(0)
    answer["state"] = "SENDING"
    page.clock.run_for(2100)
    expect(box(page)).to_contain_text("보내는 중이에요.")
    expect(box(page)).not_to_contain_text("도착")
    # 60초가 지나면 멈추고 직접 확인하게 한다. 요청 제한 시간도 이 시계를 써서 응답을 받으며 넘긴다.
    again = press(page, "다시 확인")
    for _ in range(24):
        with page.expect_response(DELIVERY):
            page.clock.run_for(2100)
    expect(again).to_have_count(0)
    for _ in range(6):
        page.clock.run_for(2100)
    expect(again).to_be_visible()
    expect(box(page)).to_contain_text("화면을 떠나도 계속 보내요.")
    expect(box(page).get_by_role("alert")).to_have_count(0)
    seen = len(asked)
    page.clock.run_for(20_000)
    assert len(asked) == seen
    page.unroute(DELIVERY)
    again.click()
    expect(box(page)).to_contain_text(FAILED)
    expect(again).to_have_count(0)


def test_t1_failed_check_offers_retry(page, desk, api):
    report = failed(api, desk)
    page.route(DELIVERY, lambda r: r.abort())
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    expect(box(page).get_by_role("alert")).to_contain_text("서버에 연결하지 못했어요.")
    expect(press(page, "다시 보내기")).to_have_count(0)
    page.unroute(DELIVERY)
    press(page, "다시 확인").click()
    expect(box(page)).to_contain_text(FAILED)


def test_t1_changed_recipient_blocks_send(page, desk, api, no_effects):
    report = approved(api, desk)
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    press(page, "보내기").click()
    change_recipient(desk.org, desk.mail)
    with no_effects():
        confirm_refused(page, "보내기", SEND, 409, "RECIPIENT_CHANGED")
        expect(box(page).get_by_role("alert")).to_contain_text(
            "받는 곳 정보가 바뀌었어요."
        )
        expect(press(page, "보내기")).to_be_disabled()
        expect(press(page, "보내기")).to_have_accessible_description(
            "받는 곳 정보가 바뀌어 보낼 수 없어요."
        )
    assert stored(report) == (0, None, 0, "APPROVED", 3)


def test_t1_sent_elsewhere_shows_that_delivery(page, desk, api, no_effects):
    report = approved(api, desk)
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    press(page, "보내기").click()
    path = f"{desk.org.id}/reports/{report}/send"
    call(api, desk.org.approver, "POST", path, {"version": 3})
    wait_state(report, "FAILED")
    with no_effects():
        confirm_refused(page, "보내기", SEND, 409, "VERSION_CONFLICT")
        expect(box(page).get_by_role("alert")).to_contain_text(
            "다른 곳에서 먼저 바뀌었어요."
        )
        expect(box(page)).to_contain_text(FAILED)
        expect(press(page, "다시 보내기")).to_be_enabled()
    assert stored(report) == (1, "FAILED", 1, "APPROVED", 5)


def test_t1_send_right_after_approval(page, desk):
    """승인하고 화면을 떠나지 않은 채 바로 보낸다."""
    report = add_report(desk.org, desk.batch, desk.mail, status="PENDING", version=2)
    sign_in(page, desk.org.approver, f"/approvals?reportId={report}")
    expect(body_box(page)).to_be_visible()
    action(page, "승인").click()
    confirm(page, "승인")
    press(page, "보내기").click()
    confirm(page, "보내기")
    expect_state(page, FAILED)
    assert stored(report) == (1, "FAILED", 1, "APPROVED", 5)
