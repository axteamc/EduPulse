"""DESIGN §6.5·§7: 결과 불명과 실패 안내는 남색으로 표시한다."""

from playwright.sync_api import expect

from tests.support.reports import add_report
from tests.support.w4 import CALLS, add_audit, add_call, admin_at, box, unknown

ACCENT = "rgb(0, 28, 145)"


def test_gate_unknown_delivery_box_has_accent_border(page, desk, api):
    unknown(api, desk)
    admin_at(page, desk.org, "/history")
    page.get_by_role("link", name="확인하러 가기").click()
    text = box(page).get_by_text("자동으로 다시 보내지 않아요.")
    expect(text).to_be_visible()
    expect(text.locator("..")).to_have_css("border-top-color", ACCENT)


def test_gate_unknown_history_tag_is_accent(page, desk):
    report = add_report(desk.org, desk.batch, desk.mail, status="APPROVED", version=5)
    add_audit(
        *(desk.org, report, 5, "2025-02-24 10:00+09"),
        action="UNKNOWN",
        before="APPROVED",
        after="APPROVED",
    )
    admin_at(page, desk.org, "/history")
    page.get_by_label("언제부터").fill("2025-02-01")
    page.get_by_label("언제까지").fill("2025-02-28")
    page.get_by_role("button", name="보기", exact=True).click()
    tag = page.get_by_role("table").get_by_text("도착했는지 알 수 없어요", exact=True)
    expect(tag).to_have_css("background-color", ACCENT)


def test_gate_failed_call_code_is_accent(page, desk):
    report = add_report(desk.org, desk.batch, desk.mail)
    add_call(
        *(desk.org, report, "2025-02-24 09:12+09"),
        result="TIMEOUT",
        error="MODEL_TIMEOUT",
    )
    admin_at(page, desk.org, "/llm-logs")
    page.get_by_label("언제부터").fill("2025-02-01")
    page.get_by_label("언제까지").fill("2025-02-28")
    with page.expect_response(
        lambda r: CALLS.search(r.url) and "2025-02-01" in r.url
    ) as calls:
        page.get_by_role("button", name="보기", exact=True).click()
    assert calls.value.json()["items"][0]["errorCode"] == "MODEL_TIMEOUT"
    tag = page.get_by_role("table").get_by_text("시간 초과", exact=True)
    expect(page.get_by_role("table")).not_to_contain_text("MODEL_TIMEOUT")
    expect(tag).to_have_css("background-color", ACCENT)
