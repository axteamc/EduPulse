"""S01 학습자: 지원 대상과 제외 사유, 필터, 최대 10명 초안."""

import re
from uuid import uuid4

import pytest
from playwright.sync_api import expect
from tests.steps.d2_2.school import OLD, UNTIL, DAY, WEEK, School, add_teacher
from tests.support.orgs import rows
from tests.support.reports import add_recipient
from tests.support.w3 import GENERATIONS, RECIPIENTS, heading, sign_in
from tests.support.w4 import refuse


@pytest.fixture
def crowd(org):
    """안내할 수 있는 12명, 수신처 없는 한 명, 최근에 학습한 한 명."""
    school = School(org).course("K1", "NO_DATA", "입문").course("K2", "NO_DATA", "심화")
    for n in range(1, 13):
        school.event(f"U-{n:02}", "K1", OLD)
        add_recipient(org, f"U-{n:02} 메일", user=f"U-{n:02}")
    # 다른 강좌에서 최근에 활동한 사람
    school.event("U-01", "K2", UNTIL - 2 * DAY)
    school.event("U-NOMAIL", "K1", OLD)
    school.event("U-NOW", "K1", UNTIL - DAY)
    add_recipient(org, "U-NOW 메일", user="U-NOW")
    return school.save()


def pick(page, user):
    return page.get_by_role("checkbox", name=f"{user} 선택", exact=True)


def make(page):
    return page.get_by_role("button", name=re.compile("초안 만들기"))


def results(page):
    return page.get_by_role("list", name="요청 결과").get_by_role("listitem")


def progress(page):
    return page.get_by_test_id("bulk-progress")


def count(org):
    return rows(
        "SELECT count(*),count(DISTINCT subject_user_id) FROM generations WHERE org_id=%s",
        org.id,
    )[0]


def row(page, user):
    return page.locator("main").get_by_role("row").filter(has_text=user)


def test_t1_targets_reasons_and_filters(page, crowd, no_effects):
    with no_effects():
        sign_in(page, crowd.org.requester, "/learners")
        expect(page.get_by_role("region", name="학습자 목록")).to_contain_text(
            "연습용 가상 자료"
        )
        expect(row(page, "U-02")).to_contain_text("다시 시작 돕기")
        expect(row(page, "U-02")).to_contain_text("2025년 2월 11일")
        expect(row(page, "U-NOMAIL")).to_have_count(0)
        page.get_by_role("button", name=re.compile("^안내: ")).click()
        expect(row(page, "U-NOMAIL")).to_contain_text("등록된 이메일이 없어요")
        expect(pick(page, "U-NOMAIL")).to_be_disabled()
        expect(row(page, "U-NOW")).to_contain_text("최근 7일 안에 학습했어요")
        # 다른 강좌는 활동 여부만 보인다(N04).
        page.get_by_role("button", name=re.compile("^강의: ")).click()
        expect(page).to_have_url(re.compile("courseId=K1"))
        expect(row(page, "U-01")).to_contain_text("있음")
        assert "심화" not in page.locator("main table").inner_text()
        assert "K2" not in page.locator("main table").inner_text()
        page.get_by_role("button", name=re.compile("^필요한 안내: ")).click()
        expect(row(page, "U-02")).to_have_count(0)


def test_t1_ten_people_are_asked_one_by_one(page, crowd, clean_console):
    sign_in(page, crowd.org.requester, "/learners")
    asked, open_now = [], [0]

    def slow(route):
        open_now[0] += 1
        assert open_now[0] == 1, "앞 요청이 끝나기 전에 다음 사람을 요청했다"
        asked.append(route.request.headers["idempotency-key"])
        response = route.fetch()
        open_now[0] -= 1
        route.fulfill(response=response)

    page.route(GENERATIONS, slow)
    for n in range(1, 11):
        pick(page, f"U-{n:02}").check()
    expect(pick(page, "U-11")).to_be_disabled()
    expect(page.locator("main")).to_contain_text("한 번에 10명까지")
    pick(page, "U-10").uncheck()
    pick(page, "U-11").check()
    make(page).dblclick()
    expect(progress(page)).to_have_text("10명 중 10명 요청했어요", timeout=20_000)
    expect(results(page)).to_have_count(10)
    assert len(asked) == len(set(asked)) == 10
    assert count(crowd.org) == (10, 10)


def test_t1_conflict_and_failure_stay_with_their_person(page, crowd):
    sign_in(page, crowd.org.requester, "/learners")
    calls = []

    def answer(route):
        calls.append(route.request.headers["idempotency-key"])
        if len(calls) == 1:
            refuse(409, "SUPPORT_EXISTS")(route)
        elif len(calls) == 2:
            route.abort()
        else:
            route.continue_()

    page.route(GENERATIONS, answer)
    for user in ("U-02", "U-03", "U-04"):
        pick(page, user).check()
    make(page).click()
    expect(progress(page)).to_have_text("3명 중 1명 요청했어요")
    expect(results(page).nth(0)).to_contain_text("진행 중인 안내가 있어요")
    expect(results(page).nth(0).get_by_role("button")).to_have_count(0)
    expect(results(page).nth(2)).to_contain_text("초안을 만들고 있어요")
    results(page).nth(1).get_by_role("button", name="U-03 다시 시도").click()
    expect(progress(page)).to_have_text("3명 중 2명 요청했어요")
    # 결과를 모르는 실패는 같은 키로 다시 보내 두 번 만들지 않는다.
    assert calls[1] == calls[3] and len(set(calls)) == 3
    assert count(crowd.org) == (2, 2)


def test_t1_leaving_stops_the_rest(page, crowd):
    sign_in(page, crowd.org.requester, "/learners")
    held = []
    page.route(GENERATIONS, lambda r: held.append(r))
    for user in ("U-02", "U-03"):
        pick(page, user).check()
    lookups = []
    page.on(
        "request", lambda r: lookups.append(r.url) if RECIPIENTS.search(r.url) else None
    )
    with page.expect_request(GENERATIONS) as first:
        make(page).click()
    expect(make(page)).to_be_disabled()
    assert len(held) == 1 and len(lookups) == 1
    with page.expect_event("requestfailed", predicate=lambda r: r == first.value):
        page.get_by_role("navigation", name="주 메뉴").get_by_role(
            "link", name="강의"
        ).click()
        expect(heading(page)).to_have_text("강의")
        refuse(409, "SUPPORT_EXISTS")(held[0])
    assert "ERR_ABORTED" in first.value.failure
    assert len(lookups) == 1
    assert len(held) == 1
    assert count(crowd.org) == (0, 0)


def test_g1_boss_reads_and_assigned_sees_own_course(page, crowd):
    sign_in(page, crowd.org.approver, "/learners")
    expect(row(page, "U-02")).to_be_visible()
    expect(page.get_by_role("checkbox")).to_have_count(0)
    expect(make(page)).to_have_count(0)
    page.goto("/login")
    sign_in(page, add_teacher(crowd.org, "K2"), "/learners?available=all")
    expect(page.locator("main table tbody tr")).to_have_count(1)
    expect(row(page, "U-01")).to_be_visible()
    page.goto("/login")
    sign_in(page, add_teacher(crowd.org, "K2"), "/learners?courseId=K1")
    expect(page.locator("main")).to_contain_text("찾는 내용이 없어요")


def test_t1_fresh_submissions_have_distinct_keys(page, crowd):
    sign_in(page, crowd.org.requester, "/learners")
    keys = []

    def accept(route):
        keys.append(route.request.headers["idempotency-key"])
        route.fulfill(status=202, json={"id": str(uuid4())})

    page.route(GENERATIONS, accept)
    for _ in range(2):
        pick(page, "U-02").check()
        with page.expect_response(re.compile(r"/support\?")):
            make(page).click()
        expect(progress(page)).to_have_text("1명 중 1명 요청했어요")
    assert len(keys) == len(set(keys)) == 2
    assert count(crowd.org) == (0, 0)


def test_g1_assigned_past_batch_has_its_own_source(page, crowd):
    School(crowd.org).save(source="PROVIDED", created="2025-03-04 09:00+09")
    sign_in(
        page,
        add_teacher(crowd.org, "K1"),
        f"/learners?batchId={crowd.batch}&weekStart={WEEK}",
    )
    expect(row(page, "U-02")).to_be_visible()
    region = page.get_by_role("region", name="학습자 목록")
    expect(region).to_contain_text("연습용 가상 자료")
    expect(region).not_to_contain_text("제공받은 자료")


@pytest.mark.parametrize(
    "source,label", [("PROVIDED", "제공받은 자료"), (None, "자료 출처 표시 없음")]
)
def test_t1_list_sources(page, org, source, label):
    school = School(org).course("K1", "NO_DATA", "입문")
    school.event("U-01", "K1", OLD)
    add_recipient(org, "U-01 메일", user="U-01")
    school.save(source=source)
    sign_in(page, org.requester, "/learners")
    expect(row(page, "U-01")).to_be_visible()
    expect(page.get_by_role("region", name="학습자 목록")).to_contain_text(label)
    page.get_by_role("navigation", name="주 메뉴").get_by_role(
        "link", name="강의"
    ).click()
    expect(page.get_by_role("list", name="강의 목록")).to_contain_text(label)
