"""메뉴와 주소(화면계약_v2 §6): 역할과 배정에 따른 메뉴, 옛 주소 연결, 직접 주소의 권한 안내."""

import re

import pytest
from playwright.sync_api import expect
from tests.steps.d2_2.school import add_teacher
from tests.steps.d2_2.screens.where import at, menu, names, tabs
from tests.support.w3 import heading, sign_in
from tests.support.w4 import admin_at, record

BATCHES = re.compile(r"/batches(\?|/|$)")
ASSIGNMENTS = re.compile(r"/assignments(\?|$)")
DENIED = "이 화면을 볼 권한이 없어요."


def account(org, kind):
    return {
        "lead": org.requester,
        "assigned": add_teacher(org, "JAVA"),
        "boss": org.approver,
    }[kind]


@pytest.mark.parametrize(
    ("kind", "expected", "reports", "settings"),
    [
        ("lead", ["홈", "학습자", "강의", "보고서", "학습 자료"], ["전체 보고서", "지난 기록"], ["받아온 자료", "자료 상태"]),
        ("assigned", ["홈", "학습자", "강의", "보고서"], ["전체 보고서", "지난 기록"], None),
        ("boss", ["홈", "학습자", "강의", "보고서", "학습 자료"], ["전체 보고서", "승인할 보고서", "지난 기록"], ["자료 상태"]),
    ],
)  # fmt: skip
def test_t1_menu_follows_role_and_assignment(
    page, school, kind, expected, reports, settings, clean_console
):
    sign_in(page, account(school.org, kind), "/")
    at(page, "/home", "오늘 확인할 것")
    links = menu(page).get_by_role("link")
    expect(links).to_have_count(len(expected))
    assert names(links) == expected
    links.filter(has_text="보고서").click()
    at(page, "/reports", "보고서")
    assert names(tabs(page).get_by_role("link")) == reports
    expect(tabs(page).get_by_role("link", name="전체 보고서")).to_have_attribute(
        "aria-current", "page"
    )
    if settings is None:
        for path in ("/settings/imports", "/settings/quality", "/imports"):
            page.goto(path)
            sign_in(page, account(school.org, kind), None)
            expect(page.get_by_text(DENIED)).to_be_visible()
        return
    links.filter(has_text="학습 자료").click()
    at(
        page,
        "/settings/" + ("imports" if kind == "lead" else "quality"),
        re.compile("."),
    )
    if len(settings) > 1:
        assert names(tabs(page).get_by_role("link")) == settings


def test_t1_administrator_starts_at_history(page, school):
    admin_at(page, school.org, "/")
    at(page, "/reports/history", "지난 기록")
    links = menu(page).get_by_role("link")
    assert names(links)[:4] == ["강의", "보고서", "AI 사용 기록", "학습 자료"]
    assert names(tabs(page).get_by_role("link")) == ["전체 보고서", "지난 기록"]


@pytest.mark.parametrize(
    ("old", "new", "title"),
    [
        ("/dashboard?weekStart=2025-02-17", "/home?weekStart=2025-02-17", "오늘 확인할 것"),
        ("/risk-users?band=HIGH&stalled=true&courseId=JAVA", "/learners?courseId=JAVA", "학습자"),
        ("/diagnostics?code=CRAMMING&courseId=JAVA", "/courses?courseId=JAVA", "Java 객체지향 기초"),
        ("/history?from=2025-03-01&until=2025-03-10", "/reports/history?from=2025-03-01&until=2025-03-10", "지난 기록"),
        ("/imports?state=FAILED", "/settings/imports?state=FAILED", "받아온 자료"),
        ("/quality", "/settings/quality", "자료 상태"),
    ],
)  # fmt: skip
def test_t1_old_addresses_keep_their_conditions(page, school, old, new, title):
    sign_in(page, school.org.requester, old)
    expect(heading(page)).to_have_text(title)
    assert page.url.endswith(new)


def test_t1_old_addresses_by_role(page, school):
    sign_in(page, school.org.approver, "/approvals?view=inline")
    at(page, "/reports/approvals", "승인할 보고서")
    assert page.url.endswith("?view=inline")
    page.goto("/login")
    admin_at(page, school.org, "/dashboard?batchId=" + school.batch)
    at(page, "/reports/history", "지난 기록")
    assert "batchId" not in page.url


@pytest.mark.parametrize("path", ["/home", "/learners", "/risk-users"])
def test_g2_administrator_has_no_home_or_learners(page, school, path):
    asked = record(page, re.compile(r"/(home|support)(\?|$)"))
    admin_at(page, school.org, "/courses")
    expect(heading(page)).to_have_text("강의")
    page.goto(path)
    # 로그인 뒤 첫 화면으로 정한 주소(/home)는 이력으로 바뀐다.
    admin_at(page, school.org, path)
    if path == "/home":
        at(page, "/reports/history", "지난 기록")
    else:
        expect(page.get_by_text(DENIED)).to_be_visible()
    assert [u for u in asked if "/api/" in u] == []


def test_g1_assigned_teacher_never_asks_for_batches(page, school, clean_console):
    asked = record(page, BATCHES)
    sign_in(page, add_teacher(school.org, "JAVA"), "/")
    at(page, "/home", "오늘 확인할 것")
    for name, title in (("학습자", "학습자"), ("강의", "강의"), ("보고서", "보고서")):
        menu(page).get_by_role("link", name=name).click()
        expect(heading(page)).to_have_text(title)
        page.wait_for_load_state("networkidle")
    expect(page.locator("main")).not_to_contain_text("권한이 없")
    assert asked == []


def test_g1_unknown_assignment_hides_settings_and_retries(page, school):
    failing = [True]
    page.route(
        ASSIGNMENTS,
        lambda r: r.abort() if failing[0] else r.continue_(),
    )
    sign_in(page, school.org.requester, "/")
    expect(heading(page)).to_have_text("오늘 확인할 것")
    expect(menu(page).get_by_role("link", name="보고서")).to_be_visible()
    expect(menu(page).get_by_role("link", name="학습 자료")).to_have_count(0)
    failing[0] = False
    menu(page).get_by_role("button", name="메뉴 다시 불러오기").click()
    expect(menu(page).get_by_role("link", name="학습 자료")).to_be_visible()


def test_t1_back_restores_conditions(page, school):
    sign_in(page, school.org.requester, "/learners")
    choice = page.get_by_role("button", name=re.compile("^필요한 안내: "))
    choice.click()
    expect(choice).to_have_text("계속 들을지 묻기")
    choice.click()
    expect(page).to_have_url(re.compile("type=RETURN"))
    menu(page).get_by_role("link", name="강의").click()
    page.get_by_role("link", name=re.compile("Java 객체지향 기초")).click()
    expect(heading(page)).to_have_text("Java 객체지향 기초")
    page.go_back()
    expect(heading(page)).to_have_text("강의")
    page.go_back()
    expect(choice).to_have_text("다시 시작 돕기")
