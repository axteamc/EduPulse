"""재시도를 접수한 뒤 상태 확인이 실패하면 지난 시도의 실패를 지금 결과로 말하지 않는다."""

from playwright.sync_api import expect

from tests.support.w3 import sign_in
from tests.support.w4 import DELIVERY, box, confirm_delivery, failed, press, result


def test_gate_accepted_retry_is_not_shown_as_failed(page, desk, api):
    report = failed(api, desk)
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    press(page, "다시 보내기").click()
    page.route(DELIVERY, lambda r: r.abort())
    confirm_delivery(page, "다시 보내기", 6)
    expect(result(page)).to_have_text("다시 보내기 시작했어요")
    expect(press(page, "다시 확인")).to_be_visible()
    expect(box(page)).not_to_contain_text("받는 곳에 도착하지 않았어요.")
