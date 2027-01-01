"""시연판(VITE_SIGNUP=1, D0_MODE=demo) 화면: 가입 승인, 체험 입장, 연습 발송.

기본 회귀에는 들지 않는다. 저장소 루트에서 실행한다.

    docker compose -f compose.yaml -f tests/demo/compose.yaml --profile browser \\
        -p demo-screens up -d --build --wait web worker
    docker compose -f compose.yaml -f tests/demo/compose.yaml --profile browser \\
        -p demo-screens run --rm --build -v "$PWD/shots:/out" browser python3 -m pytest \\
        tests/demo/screens.py -q -p tests.support.screens -p no:cacheprovider \\
        --import-mode=importlib
    docker compose -f compose.yaml -f tests/demo/compose.yaml --profile browser \\
        -p demo-screens down -v --rmi local
"""

import re
from uuid import uuid4

import psycopg
import pytest
from playwright.sync_api import expect
from signup_access import GRANT

from tests.support.orgs import PASSWORD, rows
from tests.support.screens import OWNER_DB
from tests.support.w3 import confirm, sign_in
from tests.support.w4 import approved, assert_fits, box, press, stored

WIDTHS = [360, 768, 1440]
ROLE_TEXT = {
    "REQUESTER": "승인하면 오늘부터 이 기관 전체의 자료를 보고 올리는 보고 담당이 돼요.",
    "APPROVER": "승인하면 이 기관의 보고서를 승인하고 보낼 수 있어요. 강의 배정은 만들지 않아요.",
}
ACCOUNT = "SELECT active, pending FROM accounts WHERE email=%s"
ASSIGNED = """SELECT count(*) FROM course_assignments c JOIN accounts a
    ON a.id=c.account_id WHERE a.email=%s"""


@pytest.fixture(scope="session", autouse=True)
def access():
    with psycopg.connect(OWNER_DB) as db:
        db.execute(GRANT)


def shot(page, name, viewport):
    page.screenshot(path=f"/out/{name}-{viewport}.png")


def apply(role):
    """접속 주소마다 신청 횟수가 제한되므로 신청 행을 바로 넣는다."""
    name = f"new-{uuid4().hex[:8]}"
    with psycopg.connect(OWNER_DB) as db:
        db.execute(
            """INSERT INTO accounts (id,org_id,email,password_hash,role,active,pending)
            SELECT %s,'O1',%s,password_hash,%s,false,true
            FROM accounts WHERE email='r1@example.test'""",
            (uuid4(), f"{name}@example.test", role),
        )
    return name


def row(page, name):
    return page.get_by_role("listitem").filter(has_text=name)


@pytest.mark.parametrize("viewport", WIDTHS, indirect=True)
@pytest.mark.parametrize("role", ROLE_TEXT)
def test_x01_dialog_tells_what_the_role_can_do(page, role, viewport):
    name = apply(role)
    mail = f"{name}@example.test"
    sign_in(page, "admin", "/signups")
    dialog = page.get_by_role("dialog", name="승인할까요?")
    row(page, name).get_by_role("button", name="승인").click()
    expect(dialog).to_contain_text(ROLE_TEXT[role])
    for other, text in ROLE_TEXT.items():
        if other != role:
            expect(dialog).not_to_contain_text(text)
    shot(page, f"x01-approve-{role.lower()}", viewport)
    dialog.get_by_role("button", name="취소").click()
    assert rows(ACCOUNT, mail) == [(False, True)]
    row(page, name).get_by_role("button", name="승인").click()
    confirm(page, "승인")
    expect(page.locator("main").get_by_role("status")).to_contain_text("승인했어요")
    expect(row(page, name)).to_have_count(0)
    assert_fits(page, viewport)
    assert rows(ACCOUNT, mail) == [(True, False)]
    assert rows(ASSIGNED, mail) == [(int(role == "REQUESTER"),)]
    page.get_by_role("button", name="로그아웃").click()
    sign_in(page, name, None)


def test_x02_request_form_reaches_the_waiting_list(page):
    name = f"new-{uuid4().hex[:8]}"
    page.goto("/signup")
    page.get_by_label("이메일").fill(f"{name}@example.test")
    page.get_by_label(re.compile("^비밀번호")).fill(PASSWORD)
    page.get_by_label("소속 기관").select_option("O1")
    page.get_by_label("역할").select_option("REQUESTER")
    with page.expect_response(re.compile("/api/v1/signups$")) as sent:
        page.get_by_role("button", name=re.compile("가입 신청")).click()
    assert sent.value.status == 201
    assert rows(ACCOUNT, f"{name}@example.test") == [(False, True)]
    sign_in(page, "admin", "/signups")
    expect(row(page, name)).to_contain_text("기관 O1 · 교육자")


@pytest.mark.parametrize("viewport", WIDTHS, indirect=True)
def test_x02_reject_removes_only_the_request(page, viewport):
    name = apply("REQUESTER")
    sign_in(page, "admin", "/signups")
    row(page, name).get_by_role("button", name="거절").click()
    dialog = page.get_by_role("dialog", name="거절할까요?")
    expect(dialog).to_contain_text(
        "신청이 지워지고 되돌릴 수 없어요. 같은 이메일로 다시 신청할 수 있어요."
    )
    shot(page, "x02-reject", viewport)
    confirm(page, "거절")
    expect(page.locator("main").get_by_role("status")).to_contain_text("거절했어요")
    assert rows(ACCOUNT, f"{name}@example.test") == []


def test_x02_stopped_account_cannot_be_decided(page):
    """목록을 연 사이에 정지로 바뀐 계정은 승인도 거절도 되지 않는다."""
    name = apply("APPROVER")
    mail = f"{name}@example.test"
    sign_in(page, "admin", "/signups")
    expect(row(page, name)).to_be_visible()
    with psycopg.connect(OWNER_DB) as db:
        db.execute("UPDATE accounts SET pending=false WHERE email=%s", (mail,))
    row(page, name).get_by_role("button", name="승인").click()
    confirm(page, "승인")
    expect(page.locator("main").get_by_role("alert")).to_have_text(
        "이미 처리한 신청이에요."
    )
    expect(row(page, name)).to_have_count(0)
    assert rows(ACCOUNT, mail) == [(False, False)]


@pytest.mark.parametrize("viewport", WIDTHS, indirect=True)
def test_x03_start_says_only_that_data_is_synthetic(page, viewport):
    page.goto("/start#key=demo-screens-only-code")
    main = page.locator("body")
    expect(main).to_contain_text("연습용으로 만든 가상 자료예요.")
    expect(main).not_to_contain_text(re.compile("보내지(는)? 않"))
    shot(page, "x03-start", viewport)
    page.get_by_role("button", name=re.compile("^교육 관리자로")).click()
    expect(page.get_by_role("navigation", name="주 메뉴")).to_be_visible()


@pytest.mark.parametrize("viewport", WIDTHS, indirect=True)
def test_x03_practice_send_from_dialog_to_result(page, desk, api, viewport):
    report = approved(api, desk)
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    press(page, "보내기").click()
    dialog = page.get_by_role("dialog", name="보낼까요?")
    expect(dialog).to_contain_text("연습용이라 실제로 보내지는 않아요.")
    expect(dialog).not_to_contain_text("취소할 수 없어요")
    shot(page, "x03-send", viewport)
    confirm(page, "보내기")
    expect(box(page)).to_contain_text(
        "보낸 것으로 처리했어요. 연습용이라 실제로 보내지는 않았어요.", timeout=20_000
    )
    box(page).scroll_into_view_if_needed()
    shot(page, "x03-sent", viewport)
    assert_fits(page, viewport)
    assert stored(report)[1] == "ACCEPTED"
    query = "SELECT provider_ref FROM deliveries WHERE report_id=%s"
    assert rows(query, report)[0][0].startswith("practice-")
