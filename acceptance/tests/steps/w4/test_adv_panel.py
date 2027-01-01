"""관문 뒤 적대적 리뷰: 발송 패널의 회귀 누락과 초점."""

import re

import psycopg
from playwright.sync_api import expect

from tests.support.orgs import rows
from tests.support.screens import OWNER_DB
from tests.support.w3 import confirm, sign_in
from tests.support.w4 import (
    RECONCILE,
    SEND,
    admin_at,
    approved,
    box,
    call,
    confirm_refused,
    failed,
    press,
    unknown,
)


def withdraw(desk) -> None:
    """수신 동의를 철회한다. 수신처 버전은 그대로다."""
    with psycopg.connect(OWNER_DB) as db:
        db.execute(
            "UPDATE recipients SET revoked_at=now() WHERE org_id=%s AND id=%s",
            (desk.org.id, desk.mail),
        )


def test_adv_withdrawn_recipient_blocks_send(page, desk, api):
    report = approved(api, desk)
    withdraw(desk)
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    expect(press(page, "보내기")).to_have_accessible_description(
        "받는 곳 정보가 바뀌어 보낼 수 없어요."
    )
    expect(press(page, "보내기")).to_be_disabled()


def test_adv_withdrawn_while_confirming_closes_send(page, desk, api, no_effects):
    """확인 창을 연 사이 철회되면 400을 알리고 수신처를 다시 확인해 발송을 막는다."""
    report = approved(api, desk)
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    press(page, "보내기").click()
    withdraw(desk)
    with no_effects():
        confirm_refused(page, "보내기", SEND, 400, "RECIPIENT_UNAVAILABLE")
    expect(box(page).get_by_role("alert")).to_contain_text(
        "지금 보낼 수 없는 곳이에요."
    )
    expect(press(page, "보내기")).to_have_accessible_description(
        "받는 곳 정보가 바뀌어 보낼 수 없어요."
    )
    expect(press(page, "보내기")).to_be_disabled()


def test_adv_settled_elsewhere_drops_evidence(page, desk, api):
    """다른 관리자가 먼저 대사하면 적던 증빙을 지워 떠날 때 경고하지 않는다."""
    report = unknown(api, desk)
    delivery = rows("SELECT id FROM deliveries WHERE report_id=%s", report)[0][0]
    leaving = """() => {
        const event = new Event('beforeunload', {cancelable: true});
        dispatchEvent(event);
        return event.defaultPrevented;
    }"""
    admin_at(page, desk.org, "/history")
    page.get_by_role("link", name="확인하러 가기").click()
    press(page, "도착하지 않았어요").click()
    box(page).get_by_role("textbox", name=re.compile("확인 번호")).fill("prov-late")
    assert page.evaluate(leaving) is True
    press(page, "결과 기록하기").click()
    call(
        *(api, "admin", "POST"),
        f"{desk.org.id}/deliveries/{delivery}/reconcile",
        {"version": 4, "outcome": "ACCEPTED", "evidenceRef": "prov-first"},
    )
    confirm(page, "도착하지 않음")
    expect(box(page)).to_contain_text("보냈어요.")
    expect(page.get_by_test_id("version")).to_have_text("5번째 저장본")
    page.wait_for_function(f"() => !({leaving})()")


def test_adv_finished_check_never_times_out(page, desk, api):
    """결과를 받은 뒤 60초가 지나도 자동 확인을 멈췄다고 하지 않는다."""
    report = failed(api, desk)
    page.clock.install()
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    expect(press(page, "다시 보내기")).to_be_enabled()
    page.clock.run_for(70_000)
    expect(press(page, "다시 보내기")).to_be_enabled()
    expect(box(page)).not_to_contain_text("시간이 걸리고 있어요.")


def test_adv_lost_send_keeps_focus(page, desk, api):
    """연결이 끊겨 창이 닫혀도 키보드 초점을 잃지 않는다."""
    report = approved(api, desk)
    page.route(SEND, lambda r: r.abort())
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    press(page, "보내기").click()
    confirm(page, "보내기")
    expect(box(page).get_by_role("alert")).to_contain_text("서버에 연결하지 못했어요.")
    expect(press(page, "보내기")).to_be_enabled()
    expect(box(page).get_by_role("alert")).to_be_focused()


def test_adv_lost_reconcile_keeps_focus(page, desk, api):
    unknown(api, desk)
    page.route(RECONCILE, lambda r: r.abort())
    admin_at(page, desk.org, "/history")
    page.get_by_role("link", name="확인하러 가기").click()
    press(page, "도착했어요").click()
    box(page).get_by_role("textbox", name=re.compile("확인 번호")).fill("prov-1")
    press(page, "결과 기록하기").click()
    confirm(page, "도착 확인")
    expect(box(page).get_by_role("alert")).to_contain_text("서버에 연결하지 못했어요.")
    expect(press(page, "결과 기록하기")).to_be_enabled()
    expect(box(page).get_by_role("alert")).to_be_focused()
