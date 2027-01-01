"""역할별 여정. U1 세 과제의 누름 수, 세 폭, U5 주간 교대."""

import json
import re
from dataclasses import replace

import pytest
from playwright.sync_api import expect
from tests.steps.d2_2.school import School, add_teacher
from tests.steps.d2_2.screens.tally import Tally
from tests.steps.d2_2.screens.where import at, fits
from tests.support.orgs import Event, add_batch, rows
from tests.support.reports import add_recipient, add_report
from tests.support.w3 import (
    WORKER,
    action,
    ask,
    body_box,
    confirm,
    heading,
    progress,
    sign_in,
    sign_out,
)
from tests.support.w4 import admin_at, approved, press, result, step, stored, unknown

WAIT = """SELECT extract(epoch FROM coalesce(g.finished_at,now())-g.created_at)
    FROM generations g WHERE g.org_id=%s"""


@pytest.fixture
def desk_of(school):
    """수신처가 있는 학교. 안내할 수 있는 사람은 셋이다."""
    people = [e[3] for e in school.events if e[4] == "JAVA"][:3]
    for user in people:
        add_recipient(school.org, f"{user} 메일", user=user)
    add_recipient(school.org, "기관 메일")
    return school, people


def submit_and_send(page, school, tally):
    """교육자가 제출하고 교육 관리자가 승인한 뒤 따로 발송한다."""
    action(page, "승인 요청").click()
    with page.expect_response(re.compile("/submit$")) as submitted:
        confirm(page, "승인 요청")
    assert submitted.value.json()["status"] == "PENDING"
    expect(page.locator("main")).not_to_contain_text("PENDING")
    expect(step(page)).to_contain_text("승인 대기")
    tally.stop()
    sign_out(page)
    sign_in(page, school.org.approver, None)
    expect(heading(page)).to_have_text("오늘 확인할 것")
    tally.start()
    page.get_by_role("link", name="승인하러 가기").click()
    page.get_by_role("list", name="승인을 기다리는 보고서").get_by_role("link").click()
    action(page, "승인").click()
    confirm(page, "승인")
    press(page, "보내기").click()
    confirm(page, "보내기")
    expect(result(page)).to_contain_text("보내기 시작했어요", timeout=WORKER)
    tally.stop()


def summary(page, name, tally, school):
    """측정 기록. docs/effect/D2.2.md에 옮긴다."""
    waits = [float(w) for (w,) in rows(WAIT, school.org.id)]
    found = {
        "task": name,
        "presses": len(tally.presses),
        "screens": tally.screens,
        "typed": tally.typed,
        "mock_generation_seconds": [round(w, 2) for w in waits],
        "steps": tally.presses,
    }
    print("U1", json.dumps(found, ensure_ascii=False))
    assert tally.typed == 0, "숫자나 대상을 다시 입력하지 않는다"
    return found


def test_t1_org_summary_from_home(page, desk_of):
    school, _ = desk_of
    tally = Tally(page)
    sign_in(page, school.org.requester, "/home")
    expect(page.get_by_test_id("first")).to_contain_text("1차시")
    tally.start()
    page.get_by_role("navigation", name="주 메뉴").get_by_role(
        "link", name=re.compile("^보고서")
    ).click()
    page.get_by_role("button", name=re.compile("기관 메일")).click()
    ask(page).click()
    expect(progress(page)).to_contain_text("초안을 만들었어요", timeout=WORKER)
    progress(page).get_by_role("link").click()
    submit_and_send(page, school, tally)
    summary(page, "기관 요약", tally, school)


def test_t1_coaching_three_people_in_five_presses(page, desk_of):
    school, people = desk_of
    tally = Tally(page)
    sign_in(page, school.org.requester, "/home")
    expect(page.get_by_test_id("first")).to_contain_text("1차시")
    tally.start()
    page.get_by_role("navigation", name="주 메뉴").get_by_role(
        "link", name=re.compile("^학습자")
    ).click()
    for user in people:
        page.get_by_role("checkbox", name=f"{user} 선택").click()
    page.get_by_role("button", name="초안 만들기", exact=True).click()
    expect(page.get_by_test_id("bulk-progress")).to_have_text("3명 중 3명 요청했어요")
    assert len(tally.presses) == 5, tally.presses
    # 접수와 초안 완성은 다르다. 목록에 아직 없을 수 있다고 알린다.
    expect(page.get_by_text("초안은 한 사람씩 차례로 만들어요.")).to_be_visible()
    query = "SELECT count(*) FROM generations WHERE org_id=%s AND state<>'SUCCEEDED'"
    expect(page.get_by_role("link", name="만들어진 초안 보기")).to_be_visible()
    for _ in range(100):
        if rows(query, school.org.id) == [(0,)]:
            break
        page.wait_for_timeout(200)
    page.get_by_role("link", name="만들어진 초안 보기").click()
    listed = page.get_by_role("list", name="보고서 목록").get_by_role("link")
    expect(listed).to_have_count(3)
    listed.first.click()
    submit_and_send(page, school, tally)
    summary(page, "개인 코칭", tally, school)


def test_t1_improvement_from_home(page, desk_of):
    school, _ = desk_of
    tally = Tally(page)
    sign_in(page, school.org.requester, "/home")
    expect(page.get_by_test_id("first")).to_contain_text("1차시")
    tally.start()
    page.get_by_role("link", name="이 차시 보기").click()
    page.get_by_role("button", name=re.compile("학습자 질문 보기")).first.click()
    expect(page.get_by_role("list", name="1차시 학습자 질문")).to_be_visible()
    assert len(tally.presses) == 2, tally.presses
    page.get_by_role("link", name="강의 개선 보고서 만들기").click()
    page.get_by_role("button", name=re.compile("기관 메일")).click()
    ask(page).click()
    expect(progress(page)).to_contain_text("초안을 만들었어요", timeout=WORKER)
    progress(page).get_by_role("link").click()
    submit_and_send(page, school, tally)
    summary(page, "강의 개선", tally, school)


def test_t1_boss_opens_waiting_and_unsent_in_two(page, desk, api):
    """교육 관리자의 목표 누름 수. 승인 대기 2, 승인 후 미발송 2."""
    waiting = add_report(desk.org, desk.batch, desk.slack, status="PENDING")
    unsent = approved(api, desk)
    tally = Tally(page)
    sign_in(page, desk.org.approver, "/home")
    expect(page.get_by_test_id("first")).to_contain_text(
        "승인을 기다리는 보고서가 1건 있어요"
    )
    tally.start()
    page.get_by_role("link", name="승인하러 가기").click()
    page.get_by_role("list", name="승인을 기다리는 보고서").get_by_role("link").click()
    expect(action(page, "승인")).to_be_enabled()
    assert f"reportId={waiting}" in page.url
    assert len(tally.presses) == 2, tally.presses
    tally.stop()
    page.get_by_role("navigation", name="주 메뉴").get_by_role(
        "link", name=re.compile("^홈")
    ).click()
    expect(heading(page)).to_have_text("오늘 확인할 것")
    tally.reset()
    page.get_by_role("link", name="승인했지만 아직 보내지 않은 보고서 보기").click()
    page.get_by_role("list", name="보고서 목록").get_by_role("link").click()
    expect(press(page, "보내기")).to_be_enabled()
    assert f"reportId={unsent}" in page.url
    assert len(tally.presses) == 2, tally.presses


def test_t1_assigned_teacher_finishes_without_settings(page, desk_of, clean_console):
    """배정 강의만 있는 교육자는 403 없이 홈에서 학습자 질문과 초안까지 간다."""
    school, people = desk_of
    sign_in(page, add_teacher(school.org, "JAVA"), "/home")
    page.get_by_role("link", name="이 차시 보기").click()
    page.get_by_role("button", name=re.compile("학습자 질문 보기")).first.click()
    expect(page.get_by_role("list", name="1차시 학습자 질문")).to_be_visible()
    page.get_by_role("navigation", name="주 메뉴").get_by_role(
        "link", name=re.compile("^학습자")
    ).click()
    page.get_by_role("checkbox", name=f"{people[0]} 선택").click()
    page.get_by_role("button", name="초안 만들기", exact=True).click()
    expect(page.get_by_test_id("bulk-progress")).to_have_text("1명 중 1명 요청했어요")
    page.get_by_role("link", name="만들어진 초안 보기").click()
    at(page, "/reports", "보고서")


SCREENS = {
    "requester": [
        ("/home", "오늘 확인할 것"),
        ("/learners?available=all", "학습자"),
        ("/courses", "강의"),
        ("/courses?courseId=JAVA", "Java 객체지향 기초"),
        ("/reports?kind=improvement&courseId=JAVA", "보고서"),
        ("/reports/history", "지난 기록"),
        ("/settings/imports", "받아온 자료"),
        ("/settings/quality", "자료 상태"),
    ],
    "approver": [("/home", "오늘 확인할 것"), ("/reports/approvals", "승인할 보고서")],
}
BARS = """() => [...document.querySelectorAll("*")].filter((el) => {
    const style = getComputedStyle(el);
    return /auto|scroll/.test(style.overflowX) && el.scrollWidth > el.clientWidth
        && style.scrollbarWidth !== "none";
}).map((el) => el.outerHTML.slice(0, 120))"""


@pytest.mark.parametrize("viewport", [1280, 800, 390], indirect=True)
def test_t1_three_widths_without_sideways_scroll(page, viewport, desk_of):
    school, people = desk_of
    batch = school.batch
    mail = rows(
        "SELECT id FROM recipients WHERE org_id=%s AND user_id IS NULL", school.org.id
    )[0][0]
    add_report(school.org, batch, mail, status="PENDING", week="2025-02-24")
    for role, screens in SCREENS.items():
        for path, title in screens:
            sign_in(page, getattr(school.org, role), path)
            expect(heading(page)).to_have_text(title)
            page.wait_for_load_state("networkidle")
            assert fits(page), (role, path)
            assert page.evaluate(BARS) == [], (role, path)
    # 가장 좁은 폭에서도 핵심 과업을 끝까지 누를 수 있다.
    page.get_by_role("list", name="승인을 기다리는 보고서").get_by_role("link").click()
    expect(action(page, "승인")).to_be_enabled()
    assert fits(page)
    sign_out(page)
    sign_in(page, school.org.requester, "/learners")
    page.get_by_role("checkbox", name=f"{people[0]} 선택").click()
    page.get_by_role("button", name="초안 만들기", exact=True).click()
    expect(page.get_by_test_id("bulk-progress")).to_have_text("1명 중 1명 요청했어요")
    assert fits(page)


FROZEN = """SELECT r.body,r.approval_hash,r.version,g.facts,g.batch_id
    FROM reports r JOIN generations g ON g.org_id=r.org_id AND g.id=r.generation_id
    WHERE r.id=%s"""


def test_g3_next_week_owner_takes_over(page, desk, api):
    """U5. 지난주의 미발송 승인본, 반려, 결과 불명과 새 자료를 다음 담당자가 이어받는다."""
    org = desk.org
    unsent = approved(api, desk)
    other = replace(desk, mail=add_recipient(org, "둘째 메일"))
    lost = unknown(api, other)
    returned = add_report(
        org,
        desk.batch,
        add_recipient(org, "반려 메일"),
        status="REJECTED",
        author=org.creator,
    )
    before = {r: rows(FROZEN, r) for r in (unsent, lost, returned)}
    fresh = add_batch(
        org,
        [Event("U-9", "2025-02-27 10:00")],
        until="2025-03-03",
        created="2025-03-04",
    )
    sent = stored(unsent)[0], stored(lost)[:3]

    # 교육 관리자: 홈은 새 자료를 보이고 지난주 승인본은 옛 수치로 남아 있다.
    with page.expect_response(re.compile(r"/api/v1/orgs/[^/]+/home$")) as home:
        sign_in(page, org.approver, "/home")
    assert home.value.json()["batchId"] == fresh
    expect(page.get_by_test_id("source")).not_to_contain_text(fresh[:8])
    page.get_by_role("link", name="승인했지만 아직 보내지 않은 보고서 보기").click()
    listed = page.get_by_role("list", name="보고서 목록")
    with page.expect_response(re.compile(f"/reports/{unsent}$")) as detail:
        listed.locator(f"a[href*='{unsent}']").click()
    assert detail.value.json()["facts"]["batchId"] == str(desk.batch)
    expect(body_box(page).or_(page.get_by_test_id("message")).first).to_be_visible()
    expect(page.locator("main")).not_to_contain_text(desk.batch[:8])
    expect(page.locator("main")).not_to_contain_text(fresh[:8])
    expect(press(page, "보내기")).to_be_enabled()
    page.goto(f"/reports?reportId={lost}")
    sign_in(page, org.approver, None)
    expect(page.locator("main")).to_contain_text("관리자가")
    expect(press(page, "보내기")).to_have_count(0)
    expect(press(page, "다시 보내기")).to_have_count(0)

    # 교육자: 홈에서 반려 문서로 가서 사유를 보고 새 초안으로 잇는다.
    sign_out(page)
    sign_in(page, org.requester, "/home")
    page.get_by_role("link", name="수정 요청 보고서 보기").click()
    listed.locator(f"a[href*='{returned}']").click()
    expect(page.locator("main")).to_contain_text("근거 설명이 부족해요.")
    expect(action(page, "고쳐서 다시 쓰기")).to_be_enabled()

    # 시스템 관리자: 첫 화면인 이력에서 결과 불명 문서의 대사로 간다.
    sign_out(page)
    admin_at(page, org, "/")
    page.get_by_role("link", name="확인하러 가기").click()
    expect(press(page, "도착했어요")).to_be_enabled()

    assert (stored(unsent)[0], stored(lost)[:3]) == sent
    assert {r: rows(FROZEN, r) for r in before} == before


def test_t1_mixed_states_lead_to_the_chosen_lesson(page, org):
    """확인할 차시가 있으면 상태가 섞여 있어도 그 차시로 바로 간다."""
    School(org).course("A", "SMALL_SAMPLE").course("B", "SELECTED", "비교 강의").save()
    sign_in(page, org.requester, "/home")
    expect(page.get_by_test_id("first")).to_contain_text("비교 강의 1차시")
    page.get_by_role("link", name="이 차시 보기").click()
    at(page, "/courses", "비교 강의")
    expect(page.get_by_role("button", name=re.compile("^주 선택: "))).to_contain_text(
        "2월 24일"
    )
