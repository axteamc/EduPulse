"""H01 홈: 첫 문장과 상태, 출처, 다음 행동, 주간 지표, 다른 주에 남은 일."""

import re

import pytest
from playwright.sync_api import expect
from tests.steps.d2_2.school import School, add_teacher
from tests.steps.d2_2.screens.where import at
from tests.support.reports import add_recipient, add_report
from tests.support.w3 import heading, sign_in, tile
from tests.support.w4 import refuse

HOME = re.compile(r"/home$")


def first(page):
    return page.locator("main").get_by_test_id("first")


def enter(page, org, name=None):
    sign_in(page, name or org.requester, "/")
    expect(heading(page)).to_have_text("오늘 확인할 것")


def test_t1_selected_course_leads_to_its_lesson(page, school, no_effects):
    with no_effects():
        enter(page, school.org)
        expect(first(page)).to_contain_text("Java 객체지향 기초 1차시")
        remaining = page.get_by_role(
            "link", name="다른 주에 남은 일 수정 요청 보고서 보기"
        )
        assert (
            first(page).bounding_box()["y"]
            < tile(page, "이번 주 학습자").bounding_box()["y"]
        )
        assert (
            tile(page, "진도가 멈춤").bounding_box()["y"]
            < remaining.bounding_box()["y"]
        )
        expect(remaining).to_have_attribute("href", "/reports?status=REJECTED")
        source = page.locator("main").get_by_test_id("source")
        expect(source).to_contain_text("연습용 가상 자료")
        expect(source).to_contain_text("2025년 2월 24일")
        expect(tile(page, "이번 주 학습자")).to_be_visible()
        first(page).get_by_role("link").click()
        at(page, "/courses", "Java 객체지향 기초")
        page.get_by_role("button", name="1차시 학습자 질문 보기").click()
        found = page.get_by_role("list", name="1차시 학습자 질문")
        expect(found.get_by_role("listitem")).to_have_count(4)


def test_t1_more_lessons_are_counted(page, org):
    School(org).course("A", "SELECTED").course("B", "SELECTED").save()
    enter(page, org)
    expect(first(page)).to_contain_text("A 강의 1차시 · 외 1개 차시")


@pytest.mark.parametrize(
    ("state", "sentence", "path"),
    [
        ("NONE_SELECTED", "따로 확인할 차시는 없어요", "/reports"),
        ("SMALL_SAMPLE", "학습한 사람이 적어 차시를 비교하지 않았어요", "/courses"),
        ("SHORT_OBSERVATION", "자료 기간이 짧아 차시를 비교하지 않았어요", "/courses"),
        ("NO_LESSON_INFO", "차시별 자료가 없어 비교하지 않았어요", "/courses"),
    ],
)
def test_t2_other_states_do_not_name_a_course(page, org, state, sentence, path):
    School(org).course("K1", state, "비밀 강의").save(source=None)
    enter(page, org)
    expect(first(page)).to_contain_text(sentence)
    expect(first(page)).not_to_contain_text("이번 주")  # 2025년 자료다
    expect(page.locator("main").get_by_test_id("source")).to_contain_text(
        "자료 출처 표시 없음"
    )
    assert "비밀 강의" not in first(page).inner_text()
    assert "문제 없" not in page.locator("main").inner_text()
    first(page).get_by_role("link").click()
    expect(page).to_have_url(re.compile(path))


def test_t2_recent_week_is_called_this_week(page, org):
    School(org).course("K1", "NONE_SELECTED").save()
    from datetime import datetime, timedelta

    from tests.steps.d2_2.school import KST

    today = datetime.now(KST).date()
    monday = today - timedelta(days=today.weekday() + 7)
    page.route(
        HOME,
        lambda r: r.fulfill(
            json={
                "weekStart": monday.isoformat(),
                "batchId": None,
                "source": "SIMULATED",
                "state": "NONE_SELECTED",
                "selected": [],
                "pendingApprovals": 0,
            }
        ),
    )
    enter(page, org)
    expect(first(page)).to_contain_text("이번 주에 따로 확인할 차시는 없어요")


def test_t2_no_data_guides_only_the_lead(page, org):
    enter(page, org)
    expect(first(page)).to_contain_text("아직 볼 수 있는 학습 기록이 없어요")
    first(page).get_by_role("link").click()
    at(page, "/settings/imports", "받아온 자료")
    page.goto("/login")
    enter(page, org, add_teacher(org, "K1"))
    expect(first(page)).to_contain_text("아직 볼 수 있는 학습 기록이 없어요")
    expect(first(page).get_by_role("link")).to_have_count(0)


def test_t3_boss_sees_waiting_reports_first(page, school):
    org = school.org
    for n in range(2):
        add_report(
            org, school.batch, add_recipient(org, f"메일 {n}"), status="PENDING",
            week=("2025-02-17", "2025-02-10")[n],
        )  # fmt: skip
    add_report(org, school.batch, add_recipient(org, "승인본"), status="APPROVED")
    enter(page, org, org.approver)
    expect(first(page)).to_contain_text("승인을 기다리는 보고서가 2건 있어요")
    expect(page.locator("main")).to_contain_text("1차시")
    first(page).get_by_role("link").click()
    at(page, "/reports/approvals", "승인할 보고서")
    expect(page.get_by_role("list", name="승인을 기다리는 보고서")).to_be_visible()
    page.go_back()
    page.get_by_role("link", name="승인했지만 아직 보내지 않은 보고서 보기").click()
    at(page, "/reports", "보고서")
    listed = page.get_by_role("list", name="보고서 목록").get_by_role("listitem")
    expect(listed).to_have_count(1)


def test_g1_assigned_home_shows_only_its_courses(page, school):
    enter(page, school.org, add_teacher(school.org, "SQL"))
    expect(first(page)).to_contain_text("따로 확인할 차시는 없어요")
    table = page.get_by_role("region", name="강의별 주간 지표")
    expect(table.get_by_role("row")).to_have_count(2)
    expect(table).to_contain_text("SQL")
    assert "JAVA" not in page.locator("main").inner_text()


def test_t2_failed_home_is_retried_alone(page, school):
    failing = [True]
    page.route(
        HOME,
        lambda r: refuse(500, "INTERNAL")(r) if failing[0] else r.continue_(),
    )
    enter(page, school.org)
    expect(tile(page, "이번 주 학습자")).to_be_visible()  # 다른 영역은 그대로 보인다
    failing[0] = False
    page.locator("main").get_by_role("button", name=re.compile("다시")).click()
    expect(first(page)).to_contain_text("1차시")
