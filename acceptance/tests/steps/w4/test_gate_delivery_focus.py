"""409 뒤 누른 버튼이 사라져도 키보드 초점을 잃지 않는다."""

import re

from playwright.sync_api import expect

from tests.support.orgs import rows
from tests.support.w3 import confirm, sign_in
from tests.support.w4 import (
    admin_at,
    approved,
    box,
    call,
    press,
    unknown,
    wait_state,
)

LOST = "document.activeElement === document.body"


def test_gate_send_conflict_keeps_focus(page, desk, api):
    report = approved(api, desk)
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    press(page, "보내기").click()
    path = f"{desk.org.id}/reports/{report}/send"
    call(api, desk.org.approver, "POST", path, {"version": 3})
    wait_state(report, "FAILED")
    confirm(page, "보내기")
    expect(box(page).get_by_role("alert")).to_be_visible()
    expect(press(page, "다시 보내기")).to_be_enabled()
    assert page.evaluate(LOST) is False


def test_gate_reconcile_conflict_keeps_focus(page, desk, api):
    report = unknown(api, desk)
    delivery = rows("SELECT id FROM deliveries WHERE report_id=%s", report)[0][0]
    admin_at(page, desk.org, "/history")
    page.get_by_role("link", name="확인하러 가기").click()
    press(page, "도착하지 않았어요").click()
    box(page).get_by_role("textbox", name=re.compile("확인 번호")).fill("prov-late")
    press(page, "결과 기록하기").click()
    call(
        *(api, "admin", "POST"),
        f"{desk.org.id}/deliveries/{delivery}/reconcile",
        {"version": 4, "outcome": "ACCEPTED", "evidenceRef": "prov-first"},
    )
    confirm(page, "도착하지 않음")
    expect(box(page).get_by_role("alert")).to_be_visible()
    expect(box(page)).to_contain_text("보냈어요.")
    assert page.evaluate(LOST) is False
