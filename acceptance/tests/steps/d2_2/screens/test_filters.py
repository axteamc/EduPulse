"""글자 필터: 누르면 다음 값, 화살표는 선택지 창, 조건이 바뀌어도 표 머리는 그대로."""

import re

import pytest
from playwright.sync_api import expect
from tests.steps.d2_2.school import OLD, School
from tests.support.reports import add_recipient
from tests.support.w3 import sign_in


@pytest.fixture
def learners(page, org):
    school = School(org).course("K1", "NO_DATA", "입문").course("K2", "NO_DATA", "심화")
    for user, course in (("U-1", "K1"), ("U-2", "K2"), ("U-3", "K1")):
        school.event(user, course, OLD)
    for user in ("U-1", "U-2"):
        add_recipient(org, f"{user} 메일", user=user)
    school.save()
    sign_in(page, org.requester, "/learners")
    expect(page.locator("tbody tr")).to_have_count(2)
    return page


def text(page, label):
    """글자 자체. 이름은 ‘필터: 지금 값’이다."""
    return page.get_by_role("button", name=re.compile(f"^{label}: "))


def arrow(page, label):
    return page.get_by_role("button", name=f"{label} 목록에서 고르기", exact=True)


def test_t2_text_cycles_in_order(learners):
    page = learners
    need = text(page, "필요한 안내")
    left = need.bounding_box()["x"]
    for value in ("계속 들을지 묻기", "다시 시작 돕기", "필요한 안내"):
        need.click()
        expect(need).to_have_text(value)
        # 표가 바뀌어도 글자 자리와 초점이 남아 이어서 누를 수 있다.
        expect(need).to_be_focused()
        assert need.bounding_box()["x"] == left
    who = text(page, "안내")
    expect(who).to_have_text("지금 안내할 수 있는 사람")
    who.click()
    expect(who).to_have_text("모두 보기")
    expect(page.locator("tbody tr")).to_have_count(3)


def test_t2_arrow_opens_choices(learners):
    page = learners
    course = arrow(page, "강의")
    page.mouse.move(0, 0)
    expect(course).to_have_css("opacity", "0")
    text(page, "강의").hover()
    expect(course).to_have_css("opacity", "1")
    course.click()
    menu = page.get_by_role("menu", name="강의")
    expect(menu.get_by_role("menuitemradio")).to_have_text(["전체", "K1", "K2"])
    expect(menu.get_by_role("menuitemradio", name="전체")).to_be_focused()
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    course.click()
    expect(menu.get_by_role("menuitemradio", name="전체")).to_be_focused()
    page.keyboard.press("End")
    page.keyboard.press("Enter")
    expect(menu).to_be_hidden()
    expect(text(page, "강의")).to_have_text("K2")
    expect(page.locator("tbody tr")).to_have_count(1)


def test_t2_no_match_keeps_the_filter(learners):
    page = learners
    need = text(page, "필요한 안내")
    need.click()
    expect(page.get_by_text("조건에 맞는 학습자가 없어요.")).to_be_visible()
    need.click()
    expect(page.locator("tbody tr")).to_have_count(2)


@pytest.mark.parametrize("viewport", [390], indirect=True)
def test_t2_touch_always_shows_arrows(learners):
    page = learners
    who = arrow(page, "안내")
    expect(who).to_have_css("opacity", "1")
    who.tap()
    page.get_by_role("menuitemradio", name="모두 보기").tap()
    expect(page.locator("tbody tr")).to_have_count(3)
