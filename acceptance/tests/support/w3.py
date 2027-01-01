"""W3 화면 시험이 같이 쓰는 조작과 위치."""

import re

from playwright.sync_api import expect

from tests.support.orgs import PASSWORD

GENERATIONS = re.compile(r"/generations$")
GENERATION = re.compile(r"/generations/[0-9a-f-]{36}$")
REPORTS = re.compile(r"/api/v1/orgs/[^/]+/reports(\?|$)")
REPORT = re.compile(r"/api/v1/orgs/[^/]+/reports/[0-9a-f-]{36}$")
RECIPIENTS = re.compile(r"/recipients(\?|$)")
WORKER = 20_000


def sign_in(page, name, path):
    """path가 None이면 이미 연 로그인 화면을 쓴다."""
    if path:
        page.goto(path)
    page.get_by_label("이메일").fill(f"{name}@example.test")
    page.get_by_label("비밀번호").fill(PASSWORD)
    page.get_by_role("button", name="로그인").click()
    expect(page.get_by_role("navigation", name="주 메뉴")).to_be_visible()


def sign_out(page):
    page.get_by_role("button", name="로그아웃").click()
    expect(page.get_by_label("비밀번호")).to_be_visible()


def heading(page):
    return page.locator("main h1")


def panel(page):
    return page.get_by_role("region", name="새 초안 만들기")


def progress(page):
    return panel(page).get_by_role("group", name="초안 만들기 상태")


def ask(page):
    return panel(page).get_by_role("button", name=re.compile("^(초안|다시) 만들기"))


def option(page, name):
    return panel(page).get_by_role("button", name=re.compile(name))


def chip(page, group, name):
    return page.get_by_role("group", name=group, exact=True).get_by_role(
        "button", name=re.compile(f"^{re.escape(name)}")
    )


def tile(page, name):
    return page.locator("main").get_by_role("group", name=name, exact=True)


def choose_filter(page, label, choice):
    page.get_by_role("button", name=f"{label} 목록에서 고르기").click()
    page.get_by_role("menu", name=label, exact=True).get_by_role(
        "menuitemradio", name=re.compile(f"^{re.escape(choice)}")
    ).click()


def editor_text(body):
    """사람이 보는 제목과 목록 기호. DB는 원문으로 검증한다."""
    return re.sub(r"(?m)^- ", "• ", re.sub(r"(?m)^## ", "■ ", body))


def preview(page):
    return page.get_by_test_id("message")


def body_box(page):
    return page.get_by_role("textbox", name=re.compile("^보고서 글"))


def action(page, name):
    return (
        page.locator("main")
        .get_by_role("region", name="할 수 있는 일")
        .get_by_role("button", name=re.compile(f"^{name}"))
    )


def confirm(page, name):
    """확인 창의 실행 버튼을 누른다."""
    page.get_by_role("dialog").get_by_role("button", name=name, exact=True).click()


def outcome(page):
    return page.get_by_test_id("outcome")


def report_link(scope, report):
    """목록에는 번호가 없어도 링크는 해당 보고서를 가리켜야 한다."""
    link = scope.locator(f'a[href*="reportId={report}"]')
    expect(link).to_be_visible()
    expect(link).not_to_contain_text(code(report))
    expect(link).not_to_contain_text(report)
    return link


def code(report):
    return "RP–" + report[:8]
