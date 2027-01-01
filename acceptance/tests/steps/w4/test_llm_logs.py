"""T3 모델 호출 화면. 비용 표기, 산정 불가, 마스킹 요약, 권한."""

import re

import pytest
from playwright.sync_api import expect

from tests.support.reports import add_report
from tests.support.w3 import heading, sign_in, tile
from tests.support.w4 import (
    CALLS,
    USAGE,
    add_call,
    admin_at,
    assert_fits,
    record,
)

AT = "2025-02-24 09:12+09"


@pytest.fixture
def report(desk):
    return add_report(desk.org, desk.batch, desk.mail)


def lines(page):
    return page.get_by_role("table").locator("tbody tr")


def open_calls(page, desk):
    """기관을 고르면 주소의 조건이 지워져 기간을 화면에서 넣는다."""
    admin_at(page, desk.org, "/llm-logs")
    page.get_by_label("언제부터").fill("2025-02-01")
    page.get_by_label("언제까지").fill("2025-02-28")
    page.get_by_role("button", name="보기", exact=True).click()


def test_t3_costs_keep_eight_places(page, desk, report, no_effects):
    # (1000*1 + 500*2)/1e6 = 0.002, (1000*0 + 0*0) = 0, 단가 없음 = null
    add_call(desk.org, report, AT)
    add_call(desk.org, report, "2025-02-23 09:12+09", prices=("0", "0"))
    add_call(
        *(desk.org, report, "2025-02-22 09:12+09"),
        prices=(None, None),
        result="TIMEOUT",
        error="MODEL_TIMEOUT",
        output=None,
    )
    # 1000000 * 0.41076405 / 1e6 = 0.41076405
    add_call(
        *(desk.org, report, "2025-02-21 09:12+09"),
        tokens=(1_000_000, 0),
        prices=("0.41076405", "0"),
    )
    add_call(desk.org, report, "2025-03-01 00:00+09")
    with no_effects():
        with page.expect_response(
            lambda r: CALLS.search(r.url) and "2025-02-01" in r.url
        ) as calls:
            open_calls(page, desk)
        expect(heading(page)).to_have_text("AI 사용 기록")
        expect(page.get_by_test_id("hero")).to_have_text("0.41USD")
        expect(page.locator("main")).to_contain_text("0.41276405")
        expect(tile(page, "AI 사용 횟수")).to_contain_text("4회")
        expect(tile(page, "금액을 모르는 사용")).to_contain_text("1건")
        expect(lines(page)).to_have_count(4)
        costs = lines(page).locator("td").nth(5)
        expect(costs).to_have_text("USD 0.00200000")
        expect(lines(page).nth(1)).to_contain_text("0.00000000")
        expect(lines(page).nth(2)).to_contain_text("알 수 없음")
        assert calls.value.json()["items"][2]["errorCode"] == "MODEL_TIMEOUT"
        expect(lines(page).nth(2)).to_contain_text("시간 초과")
        expect(lines(page).nth(2)).not_to_contain_text("MODEL_TIMEOUT")
        expect(lines(page).nth(0)).to_contain_text("1,000 / 500")
        expect(lines(page).nth(0)).to_contain_text("4.21초")
        expect(lines(page).nth(0)).to_contain_text("2월 24일 09:12")


def test_t3_large_cost_is_not_rounded(page, desk, report):
    add_call(
        *(desk.org, report, AT),
        tokens=(1_000_000, 0),
        prices=("9007199.25474099", "0"),
    )
    open_calls(page, desk)
    expect(page.locator("main")).to_contain_text("9007199.25474099")
    expect(page.get_by_test_id("hero")).to_have_text("9,007,199.25USD")


def test_t3_half_cent_rounds_up(page, desk, report):
    add_call(desk.org, report, AT, tokens=(1_000_000, 0), prices=("1.005", "0"))
    open_calls(page, desk)
    expect(page.get_by_test_id("hero")).to_have_text("1.01USD")


def test_t3_summary_opens_below_row(page, desk, report):
    add_call(desk.org, report, AT)
    open_calls(page, desk)
    more = lines(page).first.get_by_role("button", name="내용 보기")
    expect(more).to_have_attribute("aria-expanded", "false")
    expect(page.locator("main")).not_to_contain_text("[MASKED]")
    more.click()
    expect(page.locator("main")).to_contain_text("[MASKED] week=2025-02-17")
    expect(page.locator("main")).to_contain_text("마스킹한 요약")
    close = lines(page).first.get_by_role("button", name="닫기")
    expect(close).to_be_focused()
    expect(close).to_have_attribute("aria-expanded", "true")
    close.click()
    expect(page.locator("main")).not_to_contain_text("[MASKED]")


def test_t3_no_calls(page, desk):
    open_calls(page, desk)
    expect(page.get_by_text("이 기간에 사용한 기록이 없어요.")).to_be_visible()
    expect(tile(page, "AI 사용 횟수")).to_contain_text("0회")
    expect(page.get_by_test_id("hero")).to_have_text("사용 기록 없음")


def test_t3_only_unknown_costs_is_not_zero(page, desk, report):
    add_call(desk.org, report, AT, prices=(None, None))
    open_calls(page, desk)
    expect(tile(page, "금액을 모르는 사용")).to_contain_text("1건")
    expect(page.get_by_test_id("hero")).to_have_text("금액을 알 수 없음")


def test_t3_calls_continue(page, desk, report):
    for _ in range(31):
        add_call(desk.org, report, AT)
    asked = record(page, CALLS)
    open_calls(page, desk)
    expect(lines(page)).to_have_count(30)
    before = len(asked)
    page.get_by_role("button", name="더 보기").dblclick()
    expect(lines(page)).to_have_count(31)
    expect(tile(page, "AI 사용 횟수")).to_contain_text("31회")
    assert len(asked) == before + 1


@pytest.mark.parametrize("role", ["requester", "approver"])
def test_t3_calls_are_only_for_admin(page, desk, role):
    asked = record(page, re.compile("/llm-"))
    sign_in(page, getattr(desk.org, role), "/llm-logs")
    expect(page.locator("main")).to_contain_text("이 화면을 볼 권한이 없어요.")
    api_calls = [url for url in asked if "/api/" in url]
    assert api_calls == []


def test_t3_rows_fail_apart_from_totals(page, desk, report):
    add_call(desk.org, report, AT)
    page.route(CALLS, lambda r: r.fulfill(json={"items": [{}], "nextCursor": None}))
    open_calls(page, desk)
    expect(page.get_by_test_id("hero")).to_have_text("0.00USD")
    expect(page.get_by_role("alert")).to_contain_text("요청을 처리하지 못했어요.")
    page.unroute(CALLS)
    page.get_by_role("button", name="다시 불러오기").click()
    expect(lines(page)).to_have_count(1)


def test_t3_restored_page_rechecks_access(page, desk, report):
    add_call(desk.org, report, AT)
    open_calls(page, desk)
    expect(lines(page)).to_have_count(1)
    for pattern in (CALLS, USAGE):
        page.route(pattern, lambda r: r.fulfill(status=403, json={}))
    page.evaluate(
        "dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))"
    )
    expect(page.get_by_role("alert").first).to_contain_text("볼 권한이 없어요.")
    expect(page.get_by_role("table")).to_have_count(0)
    expect(page.locator("main")).not_to_contain_text("0.00200000")


@pytest.mark.parametrize("viewport", [360, 768, 1440], indirect=True)
def test_t3_calls_fit_every_width(page, desk, report, viewport):
    add_call(desk.org, report, AT, output="x" * 400)
    open_calls(page, desk)
    lines(page).first.get_by_role("button", name="내용 보기").click()
    assert_fits(page, viewport)
