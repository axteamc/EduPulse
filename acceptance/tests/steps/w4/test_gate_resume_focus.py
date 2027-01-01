"""오류 뒤 "다시 확인"을 눌러 버튼이 사라져도 키보드 초점을 잃지 않는다."""

from playwright.sync_api import expect

from tests.support.w3 import sign_in
from tests.support.w4 import DELIVERY, box, failed, press


def test_gate_resume_keeps_focus(page, desk, api):
    report = failed(api, desk)
    page.route(DELIVERY, lambda r: r.abort())
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    expect(press(page, "다시 확인")).to_be_visible()
    page.unroute(DELIVERY)
    press(page, "다시 확인").press("Enter")
    expect(box(page)).to_contain_text("보내지 못했어요.")
    assert page.evaluate("document.activeElement === document.body") is False
