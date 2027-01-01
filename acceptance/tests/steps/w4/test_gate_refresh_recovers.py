"""리포트를 다시 받는 흐름이 되풀이되거나 멈추지 않고, 낡은 버전에서 행동을 열지 않는다."""

import re

from playwright.sync_api import expect

from tests.support.orgs import rows
from tests.support.w3 import RECIPIENTS, REPORT, confirm, sign_in
from tests.support.w4 import (
    DELIVERY,
    approved,
    box,
    call,
    failed,
    press,
    record,
    refuse,
    result,
    stored,
    unknown,
)


def reconcile_failed(api, desk, report):
    delivery = rows("SELECT id FROM deliveries WHERE report_id=%s", report)[0][0]
    call(
        *(api, "admin", "POST"),
        f"{desk.org.id}/deliveries/{delivery}/reconcile",
        {"version": 4, "outcome": "FAILED", "evidenceRef": "prov-1"},
    )


def test_gate_retry_recovers_after_report_refresh_failed(page, desk, api):
    report = failed(api, desk)
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    press(page, "다시 보내기").click()
    page.route(REPORT, lambda r: r.abort())
    confirm(page, "다시 보내기")
    expect(result(page)).to_be_focused()
    expect(box(page)).to_contain_text("최신 내용을 받지 못해 지금 상태를 알 수 없어요.")
    page.unroute(REPORT)
    page.get_by_role("button", name="다시 불러오기").click()
    expect(page.get_by_test_id("version")).to_have_text("7번째 저장본", timeout=20_000)
    expect(press(page, "다시 보내기")).to_contain_text("1번 남음")
    expect(press(page, "다시 보내기")).to_be_enabled()
    assert stored(report) == (1, "FAILED", 2, "APPROVED", 7)


def test_gate_reconciled_failure_is_not_refetched_forever(page, desk, api):
    report = unknown(api, desk)
    reconcile_failed(api, desk, report)
    reports, deliveries = record(page, REPORT), record(page, DELIVERY)
    page.clock.install()
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    expect(press(page, "다시 보내기")).to_be_enabled()
    for _ in range(5):
        page.clock.run_for(2100)
    page.wait_for_load_state("networkidle")
    expect(press(page, "다시 보내기")).to_be_enabled()
    assert (len(reports), len(deliveries)) == (2, 1)


def test_gate_retry_waits_for_report_newer_than_reconcile(page, desk, api):
    """화면 계약 §4 stale: 뒤처진 버전에서는 최신 리포트를 받을 때까지 비활성이다."""
    report = unknown(api, desk)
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
    reconcile_failed(api, desk, report)
    page.route(REPORT, lambda r: r.abort())
    with page.expect_response(RECIPIENTS):
        held[0].continue_()
    expect(page.get_by_text("최신 내용을 받지 못했어요.")).to_be_visible()
    expect(page.get_by_test_id("version")).to_have_text("4번째 저장본")
    expect(press(page, "다시 보내기")).to_be_visible()
    expect(press(page, "다시 보내기")).not_to_have_accessible_description(
        "받는 곳을 확인하고 있어요."
    )
    expect(press(page, "다시 보내기")).to_be_disabled()


def test_gate_denied_recipient_says_why(page, desk, api):
    report = approved(api, desk)
    page.route(re.compile(r"/recipients(\?|$)"), refuse(403, "FORBIDDEN"))
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    expect(press(page, "보내기")).to_be_disabled()
    expect(box(page)).to_contain_text("볼 권한이 없어요.")
