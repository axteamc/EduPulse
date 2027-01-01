"""낡은 리포트 버전과 소진된 발송에서 할 수 없는 행동을 권하지 않는다. 유실된 대사는 한 번만 기록한다."""

import re

from playwright.sync_api import expect

from tests.support.orgs import rows
from tests.support.w3 import RECIPIENTS, confirm, sign_in
from tests.support.w4 import (
    DELIVERY,
    RECONCILE,
    add_attempts,
    admin_at,
    audits,
    box,
    call,
    confirm_delivery,
    failed,
    press,
    result,
    stored,
    unknown,
)


def test_gate_reconciled_while_loading_refreshes_report(page, desk, api):
    """리포트를 받은 뒤 다른 관리자가 미접수로 대사하면 버전부터 맞춘다."""
    report = unknown(api, desk)
    delivery = rows("SELECT id FROM deliveries WHERE report_id=%s", report)[0][0]
    held = []

    def hold_first(route):
        if held:
            route.continue_()
        else:
            held.append(route)

    page.route(DELIVERY, hold_first)
    with page.expect_request(DELIVERY):
        sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    expect(page.get_by_test_id("version")).to_have_text("4번째 저장본")
    call(
        *(api, "admin", "POST"),
        f"{desk.org.id}/deliveries/{delivery}/reconcile",
        {"version": 4, "outcome": "FAILED", "evidenceRef": "prov-1"},
    )
    held[0].continue_()
    expect(press(page, "다시 보내기")).to_be_enabled()
    expect(page.get_by_test_id("version")).to_have_text("5번째 저장본")


def test_gate_exhausted_delivery_does_not_offer_recipient_check(page, desk, api):
    report = failed(api, desk)
    add_attempts(report, 2, 3)
    page.route(RECIPIENTS, lambda r: r.abort())
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    expect(press(page, "다시 보내기")).to_have_accessible_description(
        "세 번 모두 시도해서 더 보낼 수 없어요."
    )
    expect(press(page, "받는 곳 다시 확인")).to_have_count(0)


def test_gate_lost_reconcile_response_is_recorded_once(page, desk, api):
    report = unknown(api, desk)
    keys = []

    def lose(route):
        keys.append(route.request.headers["idempotency-key"])
        if len(keys) == 1:
            route.fetch()
            route.abort()
        else:
            route.continue_()

    page.route(RECONCILE, lose)
    admin_at(page, desk.org, "/history")
    page.get_by_role("link", name="확인하러 가기").click()
    press(page, "도착하지 않았어요").click()
    box(page).get_by_role("textbox", name=re.compile("확인 번호")).fill("prov-1")
    press(page, "결과 기록하기").click()
    confirm(page, "도착하지 않음")
    expect(box(page).get_by_role("alert")).to_contain_text("서버에 연결하지 못했어요.")
    press(page, "결과 기록하기").click()
    confirm_delivery(page, "도착하지 않음", 5)
    expect(result(page)).to_have_text("도착하지 않은 것으로 기록했어요")
    assert keys[0] == keys[1]
    assert stored(report) == (1, "FAILED", 1, "APPROVED", 5)
    assert audits(report, "RECONCILE") == 1
