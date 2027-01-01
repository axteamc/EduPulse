"""EP-12: 수신처 확인이 한 번 실패해도 화면 안에서 회복해 발송할 수 있다."""

import re

from playwright.sync_api import expect

from tests.support.w3 import sign_in
from tests.support.w4 import approved, press

RECIPIENTS = re.compile(r"/recipients(\?|$)")


def test_gate_failed_recipient_check_can_be_retried(page, desk, api):
    report = approved(api, desk)
    page.route(RECIPIENTS, lambda r: r.abort())
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    expect(press(page, "보내기")).to_have_accessible_description(
        "받는 곳을 확인하지 못했어요."
    )
    page.unroute(RECIPIENTS)
    again = page.locator("main").get_by_role("button", name=re.compile("다시"))
    expect(again).to_be_visible()
    again.click()
    expect(press(page, "보내기")).to_be_enabled()
