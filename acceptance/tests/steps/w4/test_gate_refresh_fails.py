"""재시도·대사가 접수된 뒤 리포트를 다시 받지 못해도 지난 시도의 결과를 지금 결과로 말하지 않는다."""

import re

from playwright.sync_api import expect

from tests.support.w3 import REPORT, sign_in
from tests.support.w4 import (
    admin_at,
    box,
    confirm_delivery,
    failed,
    press,
    result,
    stored,
    unknown,
)


def test_gate_retry_accepted_but_report_refresh_fails(page, desk, api):
    report = failed(api, desk)
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    press(page, "다시 보내기").click()
    page.route(REPORT, lambda r: r.abort())
    confirm_delivery(page, "다시 보내기", 6)
    expect(result(page)).to_have_text("다시 보내기 시작했어요")
    expect(page.get_by_text("최신 내용을 받지 못했어요.")).to_be_visible()
    expect(box(page)).not_to_contain_text("받는 곳에 도착하지 않았어요.")


def test_gate_reconciled_but_report_refresh_fails(page, desk, api):
    report = unknown(api, desk)
    admin_at(page, desk.org, "/history")
    page.get_by_role("link", name="확인하러 가기").click()
    press(page, "도착했어요").click()
    box(page).get_by_role("textbox", name=re.compile("확인 번호")).fill("prov-01")
    press(page, "결과 기록하기").click()
    page.route(REPORT, lambda r: r.abort())
    confirm_delivery(page, "도착 확인", 5)
    expect(result(page)).to_have_text("도착한 것으로 기록했어요")
    expect(page.get_by_text("최신 내용을 받지 못했어요.")).to_be_visible()
    assert stored(report) == (1, "ACCEPTED", 1, "SENT", 5)
    expect(box(page)).not_to_contain_text("도착했는지 알 수 없어요.")
