"""상세의 발송 패널: 기관 전환 뒤 늦은 응답과 좁은 화면."""

import re

import pytest
from playwright.sync_api import expect

from tests.support.orgs import make_org
from tests.support.w3 import code, confirm, sign_in
from tests.support.w4 import (
    DELIVERY,
    ORGS,
    admin_at,
    assert_fits,
    box,
    press,
    record,
    unknown,
)

WEEKLY = re.compile("/analytics/weekly")


def test_gate_org_change_drops_late_delivery(page, desk, api):
    report = unknown(api, desk)
    other = make_org()
    page.route(ORGS, lambda r: r.fulfill(json={"items": [desk.org.id, other.id]}))
    sign_in(page, "admin", "/history")
    picker = page.get_by_label("기관 선택")
    # 상단의 자료 기준은 화면마다 배치를 받은 뒤 주간 값을 묻는다. 전환 전에 그 요청까지 보낸다.
    with page.expect_request(WEEKLY):
        picker.select_option(desk.org.id)
    held = []

    def hold(route):
        held.append((route, route.fetch()))

    page.route(DELIVERY, hold)
    with page.expect_request(DELIVERY), page.expect_request(WEEKLY):
        page.get_by_role("link", name="확인하러 가기").click()
    expect(page.get_by_test_id("version")).to_have_text("4번째 저장본")
    asked = record(page, re.compile("/api/v1/orgs/"))
    picker.select_option(other.id)
    expect(page).to_have_url(re.compile("/reports$"))
    route, response = held[0]
    route.fulfill(response=response)
    expect(page.locator("main h1")).to_be_visible()
    for gone in (code(report), report, "자동으로 다시 보내지 않아요"):
        expect(page.locator("main")).not_to_contain_text(gone)
    assert not [url for url in asked if desk.org.id in url or report in url]


@pytest.mark.parametrize("viewport", [360, 768, 1440], indirect=True)
def test_gate_panel_fits_with_longest_evidence(page, desk, api, viewport):
    unknown(api, desk)
    admin_at(page, desk.org, "/history")
    page.get_by_role("link", name="확인하러 가기").click()
    press(page, "도착했어요").click()
    box(page).get_by_role("textbox", name=re.compile("확인 번호")).fill("x" * 128)
    assert_fits(page, viewport)
    press(page, "결과 기록하기").click()
    dialog = page.get_by_role("dialog")
    wide, inner = dialog.evaluate("d => [d.scrollWidth, d.clientWidth]")
    assert wide <= inner
    confirm(page, "도착 확인")
    log = page.get_by_role("region", name="이 보고서의 기록")
    expect(log).to_contain_text("x" * 128)
    assert_fits(page, viewport)
