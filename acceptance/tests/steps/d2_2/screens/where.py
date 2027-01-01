"""D2.2 화면 시험이 같이 쓰는 위치."""

import re

from playwright.sync_api import expect
from tests.support.w3 import heading


def menu(page):
    return page.get_by_role("navigation", name="주 메뉴")


def tabs(page):
    return page.locator("main").get_by_role("navigation", name="화면 안 이동")


def names(links):
    """메뉴 이름. 오른쪽 코드(// 01)는 뺀다."""
    return [re.sub(r"\s*//.*", "", text).strip() for text in links.all_inner_texts()]


def at(page, path, title):
    expect(page).to_have_url(re.compile(re.escape(path) + r"([?#]|$)"))
    expect(heading(page)).to_have_text(title)


def fits(page):
    return page.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    )
