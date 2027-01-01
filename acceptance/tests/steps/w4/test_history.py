"""T3 이력 화면. 기간·리포트 조건, 합계, 이어 보기, 기관 전환."""

import re
from datetime import date, datetime, timedelta, timezone

import pytest
from playwright.sync_api import expect

from tests.support.orgs import add_batch, make_org
from tests.support.reports import add_recipient, add_report
from tests.support.w3 import code, heading, sign_in, tile
from tests.support.w4 import (
    AUDIT,
    ORGS,
    SUMMARY,
    add_audit,
    admin_at,
    assert_fits,
    record,
    unknown,
)

FEB = "/history?from=2025-02-01&until=2025-03-01"


def hero(page):
    return page.get_by_test_id("hero")


def lines(page):
    return page.get_by_role("table").locator("tbody tr")


def search(page, start, until):
    """API의 끝 날짜는 미포함이며 UI에서는 마지막 날을 고른다."""
    page.get_by_label("언제부터").fill(start)
    page.get_by_label("언제까지").fill(
        str(date.fromisoformat(until) - timedelta(days=1))
    )
    page.get_by_role("button", name="보기", exact=True).click()


def filter_report(page, report):
    """보고서 상세에서 해당 보고서의 지난 기록으로 진입한다."""
    row = (
        lines(page)
        .get_by_role("link", name="보고서 열기")
        .and_(page.locator(f'a[href*="reportId={report}"]'))
        .first
    )
    row.click()
    page.get_by_role("region", name="이 보고서의 기록").get_by_role(
        "link", name="모두 보기"
    ).click()
    expect(page).to_have_url(re.compile(f"reportId={report}"))
    search(page, "2025-02-01", "2025-03-01")


@pytest.fixture
def logged(desk):
    """2월 경계 안의 기록 5건과 경계 밖 2건."""
    first = add_report(desk.org, desk.batch, desk.mail, status="REJECTED", version=3)
    second = add_report(desk.org, desk.batch, desk.slack, status="SENT", version=4)
    add_audit(desk.org, first, 1, "2025-01-31 23:59:59+09", action="CREATE")
    add_audit(desk.org, first, 2, "2025-02-01 00:00+09", action="SUBMIT")
    add_audit(
        *(desk.org, first, 3, "2025-02-20 10:00+09"),
        action="REJECT",
        before="PENDING",
        after="REJECTED",
        reason="표현이 단정적이라 고쳐 주세요",
    )
    for version, action, after in (
        (1, "QUEUE", "APPROVED"),
        (2, "RETRY", "APPROVED"),
        (3, "ACCEPTED", "SENT"),
    ):
        at = f"2025-02-2{version} 09:12+09"
        add_audit(
            *(desk.org, second, version, at),
            action=action,
            before="APPROVED",
            after=after,
        )
    add_audit(desk.org, second, 4, "2025-03-01 00:00+09")
    return first, second


def test_t3_totals_and_rows_match_period(page, desk, logged, no_effects):
    first, second = logged
    with no_effects():
        sign_in(page, desk.org.requester, FEB)
        expect(heading(page)).to_have_text("지난 기록")
        expect(hero(page)).to_have_text("5건")
        expect(lines(page)).to_have_count(5)
        expect(tile(page, "보낸 보고서")).to_contain_text("1건")
        expect(tile(page, "수정 요청")).to_contain_text("1건")
        expect(tile(page, "다시 보낸 횟수")).to_contain_text("1건")
        expect(tile(page, "도착 확인 필요")).to_contain_text("0건")
        top = lines(page).first
        expect(top).to_contain_text("2월 23일 09:12")
        expect(top.get_by_role("link")).to_have_attribute(
            "href", f"/reports?reportId={second}"
        )
        expect(top).not_to_contain_text(code(second))
        expect(top).not_to_contain_text("APPROVED")
        expect(top).not_to_contain_text("SENT")
        expect(top).to_contain_text("승인됨 → 보냄")
        expect(page.get_by_role("table")).to_contain_text(
            "표현이 단정적이라 고쳐 주세요"
        )
        expect(page.get_by_text("모두 5건")).to_be_visible()
        # 관리자가 아니면 대사 안내가 없다.
        expect(page.get_by_role("link", name="확인하러 가기")).to_have_count(0)


def test_t3_filter_open_report_and_come_back(page, desk, logged):
    first, _ = logged
    sign_in(page, desk.org.approver, FEB)
    expect(lines(page)).to_have_count(5)
    filter_report(page, first)
    expect(lines(page)).to_have_count(2)
    expect(hero(page)).to_have_text("2건")
    expect(page).to_have_url(re.compile(f"from=2025-02-01.*reportId={first}"))
    expect(page.get_by_role("button", name="보기", exact=True)).to_be_focused()
    lines(page).first.get_by_role("link", name="보고서 열기").click()
    expect(page).to_have_url(re.compile(f"/reports\\?reportId={first}$"))
    expect(page.get_by_test_id("version")).to_have_text("3번째 저장본")
    page.go_back()
    expect(lines(page)).to_have_count(2)
    expect(page).to_have_url(re.compile(f"reportId={first}"))
    expect(page.get_by_label("리포트 ID")).to_have_count(0)
    page.get_by_role("button", name="모든 보고서 보기").click()
    expect(lines(page)).to_have_count(5)
    assert "reportId=" not in page.url
    expect(page.get_by_text("모든 보고서의 기록이에요")).to_be_visible()


@pytest.mark.parametrize(
    ("start", "until"),
    [
        ("2025-03-01", "2025-02-01"),
        ("2025-02-01", "2025-02-01"),
        ("2025-01-01", "2025-04-02"),
        ("", "2025-03-01"),
    ],
)
def test_t3_wrong_period_never_asks(page, desk, start, until):
    sign_in(page, desk.org.requester, FEB)
    expect(page.get_by_text("조건에 맞는 기록이 없어요.")).to_be_visible()
    asked = record(page, re.compile("/audit"))
    search(page, start, until)
    expect(page.get_by_role("alert")).to_have_text(
        "시작일과 종료일을 순서대로 골라 주세요. 한 번에 90일까지 볼 수 있어요."
    )
    assert asked == []
    search(page, "2025-01-01", "2025-04-01")
    expect(page.get_by_role("alert")).to_have_count(0)
    expect(page).to_have_url(re.compile("from=2025-01-01&until=2025-04-01"))


@pytest.mark.parametrize(
    "query", ["from=2025-03-01&until=2025-02-01", "from=x&until=y", "reportId=RP-0218"]
)
def test_t3_wrong_address_never_asks(page, desk, query):
    asked = record(page, re.compile("/audit"))
    sign_in(page, desk.org.requester, f"/history?{query}")
    expected = (
        "찾는 보고서가 없어요."
        if query.startswith("reportId")
        else "시작일과 종료일을 순서대로 골라 주세요."
    )
    expect(page.get_by_role("alert")).to_contain_text(expected)
    if "until=y" in query:
        expect(page.get_by_label("언제까지")).to_have_value("")
    assert asked == []


def test_t3_report_id_must_be_whole(page, desk):
    sign_in(page, desk.org.requester, FEB)
    expect(page.get_by_text("조건에 맞는 기록이 없어요.")).to_be_visible()
    asked = record(page, re.compile("/audit"))
    expect(page.get_by_label("리포트 ID")).to_have_count(0)
    sign_in(page, desk.org.requester, f"{FEB}&reportId=RP–0218")
    expect(page.get_by_role("alert")).to_contain_text("찾는 보고서가 없어요.")
    expect(page.locator("main")).not_to_contain_text("RP–0218")
    assert asked == []


def test_t3_other_org_report_is_not_found(page, desk, no_effects):
    other = make_org()
    theirs = add_report(other, add_batch(other), add_recipient(other, "다른 기관 메일"))
    with no_effects():
        with (
            page.expect_response(AUDIT) as audit,
            page.expect_response(SUMMARY) as summary,
        ):
            sign_in(page, desk.org.requester, f"{FEB}&reportId={theirs}")
        for response in (audit.value, summary.value):
            assert (response.status, response.json()["code"]) == (404, "NOT_FOUND")
    expect(page.locator("main")).not_to_contain_text("NOT_FOUND")
    expect(page.locator("main")).not_to_contain_text(theirs)
    expect(page.get_by_role("alert").first).to_contain_text("찾는 내용이 없어요.")
    expect(page.get_by_role("table")).to_have_count(0)


def test_t3_default_period_ends_today(page, desk):
    seoul = timezone(timedelta(hours=9))
    before = datetime.now(seoul).date()
    sign_in(page, desk.org.requester, "/history")
    until = page.get_by_label("언제까지").input_value()
    after = datetime.now(seoul).date()
    assert until in {str(before), str(after)}
    start = page.get_by_label("언제부터").input_value()
    span = datetime.fromisoformat(until) - datetime.fromisoformat(start)
    assert span + timedelta(days=1) == timedelta(days=30)


def test_t3_same_time_rows_continue_without_gap(page, desk):
    report = add_report(desk.org, desk.batch, desk.mail, version=31)
    for version in range(1, 32):
        add_audit(desk.org, report, version, "2025-02-10 12:00+09")
    asked = record(page, AUDIT)
    replies = []
    page.on("response", lambda r: replies.append(r) if AUDIT.search(r.url) else None)
    sign_in(page, desk.org.requester, FEB)
    expect(lines(page)).to_have_count(30)
    expect(hero(page)).to_have_text("31건")
    page.get_by_role("button", name="더 보기").dblclick()
    expect(lines(page)).to_have_count(31)
    expect(page.get_by_text("모두 31건")).to_be_focused()
    versions = [item["version"] for r in replies for item in r.json()["items"]]
    assert versions == list(range(31, 0, -1))
    expect(page.get_by_role("table")).not_to_contain_text(re.compile(r"v[0-9]+"))
    assert len(asked) == 2


def test_t3_totals_fail_apart_from_rows(page, desk, logged):
    page.route(SUMMARY, lambda r: r.abort())
    sign_in(page, desk.org.requester, FEB)
    expect(lines(page)).to_have_count(5)
    expect(page.get_by_role("alert")).to_contain_text("서버에 연결하지 못했어요.")
    page.unroute(SUMMARY)
    page.get_by_role("button", name="다시 불러오기").click()
    expect(hero(page)).to_have_text("5건")


def test_t3_admin_band_opens_oldest_unknown(page, desk, api):
    report = unknown(api, desk)
    admin_at(page, desk.org, "/history")
    expect(tile(page, "도착 확인 필요")).to_contain_text("1건")
    expect(page.locator("main")).to_contain_text("도착 확인")
    page.get_by_role("link", name="확인하러 가기").click()
    expect(page).to_have_url(re.compile(f"/reports\\?reportId={report}$"))
    expect(page.get_by_role("button", name=re.compile("도착했어요"))).to_be_visible()


def test_t3_restored_page_asks_again(page, desk, logged):
    """뒤로가기 캐시가 되살린 화면은 이전 자료를 비우고 다시 받는다."""
    sign_in(page, desk.org.requester, FEB)
    expect(lines(page)).to_have_count(5)
    held = []
    page.route(AUDIT, held.append)
    with page.expect_request(AUDIT):
        page.evaluate(
            "dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))"
        )
    expect(page.get_by_role("table")).to_have_count(0)
    held[0].continue_()
    expect(lines(page)).to_have_count(5)


def test_t3_org_change_leaves_nothing(page, desk, logged):
    first, second = logged
    other = make_org()
    batch, mail = add_batch(other), add_recipient(other, "다른 기관 메일")
    theirs = add_report(other, batch, mail)
    add_audit(other, theirs, 1, "2025-02-10 12:00+09", action="CREATE")
    page.route(ORGS, lambda r: r.fulfill(json={"items": [desk.org.id, other.id]}))
    sign_in(page, "admin", "/history")
    picker = page.get_by_label("기관 선택")
    picker.select_option(desk.org.id)
    search(page, "2025-02-01", "2025-03-01")
    expect(lines(page)).to_have_count(5)
    filter_report(page, first)
    expect(lines(page)).to_have_count(2)
    held = []
    page.route(AUDIT, held.append)
    with page.expect_request(AUDIT):
        page.get_by_role("button", name="모든 보고서 보기").click()
    # 이전 기관의 응답을 받아 두었다가 전환한 뒤에 도착시킨다.
    late = held[0].fetch()
    assert first in late.text()
    asked = record(page, re.compile("/api/v1/orgs/"))
    page.unroute(AUDIT)
    picker.select_option(other.id)
    expect(page).to_have_url(re.compile("/history$"))
    search(page, "2025-02-01", "2025-03-01")
    expect(lines(page)).to_have_count(1)
    expect(lines(page).get_by_role("link")).to_have_attribute(
        "href", f"/reports?reportId={theirs}"
    )
    expect(lines(page)).not_to_contain_text(code(theirs))
    held[0].fulfill(response=late)
    expect(lines(page)).to_have_count(1)
    expect(lines(page).get_by_role("link")).to_have_attribute(
        "href", f"/reports?reportId={theirs}"
    )
    for gone in (code(first), code(second), desk.org.id):
        expect(page.locator("main")).not_to_contain_text(gone)
    assert not [url for url in asked if f"/{desk.org.id}/" in url or first in url]


@pytest.mark.parametrize("viewport", [360, 768, 1440], indirect=True)
def test_t3_history_fits_every_width(page, desk, logged, viewport):
    long = add_report(desk.org, desk.batch, add_recipient(desk.org, "긴 사유"))
    add_audit(desk.org, long, 1, "2025-02-25 12:00+09", reason="가" * 200 + "x" * 200)
    sign_in(page, desk.org.requester, FEB)
    expect(lines(page)).to_have_count(6)
    assert_fits(page, viewport)
