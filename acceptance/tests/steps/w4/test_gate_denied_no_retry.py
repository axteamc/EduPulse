"""EP-12: 권한 부족처럼 다시 해도 같은 실패에는 반복할 버튼을 두지 않는다."""

import re

from playwright.sync_api import expect

from tests.support.w3 import sign_in
from tests.support.w4 import DELIVERY, approved, box, failed, press, refuse

RECIPIENTS = re.compile(r"/recipients(\?|$)")


def test_gate_denied_delivery_has_no_retry_button(page, desk, api):
    report = failed(api, desk)
    page.route(DELIVERY, refuse(403, "FORBIDDEN"))
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    expect(box(page).get_by_role("alert")).to_contain_text("볼 권한이 없어요.")
    expect(press(page, "다시 확인")).to_have_count(0)


def test_gate_denied_recipient_has_no_retry_button(page, desk, api):
    report = approved(api, desk)
    page.route(RECIPIENTS, refuse(403, "FORBIDDEN"))
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    expect(press(page, "보내기")).to_have_accessible_description(
        "받는 곳을 확인하지 못했어요."
    )
    expect(press(page, "받는 곳 다시 확인")).to_have_count(0)
