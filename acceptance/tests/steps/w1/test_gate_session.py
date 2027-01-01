"""관문 시험: 만료 시계, 복귀 주소의 토큰, 로그인 제한의 계정·주소 구분."""

import http.client
import re
import socket
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

PASSWORD = "local-demo"
LOGIN = "**/api/v1/auth/login"


def fill(page, email, password=PASSWORD):
    page.get_by_label("이메일").fill(email)
    page.get_by_label("비밀번호").fill(password)


def submit(page):
    page.get_by_role("button", name="로그인").click()


def lock_out(page, email):
    fill(page, email, "wrong-password")
    for status in [401] * 5 + [429]:
        with page.expect_response(LOGIN) as answer:
            submit(page)
        assert answer.value.status == status
        if status == 401:
            expect(page.get_by_role("button", name="로그인")).to_be_enabled()


@pytest.mark.parametrize("shift", [0, -2], ids=["steady", "corrected-2s-back"])
def test_gate_expiry_survives_clock_correction(page, shift):
    """로그인 중 PC 시계가 2초 되돌려져도 만료 화면이 나와야 한다."""
    page.clock.install()
    page.goto("/learners")
    fill(page, "r1@example.test")
    submit(page)
    expect(page.locator("main h1")).to_have_text("학습자")
    if shift:
        page.clock.set_system_time(page.evaluate("Date.now()") / 1000 + shift)
    page.clock.run_for(20 * 60 * 1000)
    expect(page.get_by_text("로그인 시간이 끝났어요.", exact=False)).to_be_visible()


def test_gate_next_drops_token_in_query(page):
    """코드_작성_규칙 §2 웹 3: 복귀 URL로 넘기기 전에 쿼리의 토큰을 지운다."""
    page.goto("/learners?band=HIGH&access_token=synthetic-secret")
    expect(page).to_have_url(re.compile(r"/login\?next="))
    assert "band" in page.url
    assert "synthetic-secret" not in page.url


def test_gate_two_locked_accounts_stay_locked(page):
    """먼저 잠긴 계정이 다른 계정의 429 때문에 화면에서 풀리면 안 된다."""
    page.goto("/login")
    lock_out(page, "gate-a@example.test")
    lock_out(page, "gate-b@example.test")
    button = page.get_by_role("button", name="로그인")
    expect(button).to_be_disabled()
    page.get_by_label("이메일").fill("gate-a@example.test")
    expect(button).to_be_disabled()


def test_gate_limit_separates_client_addresses(api):
    """한 접속 주소의 실패가 다른 주소의 같은 계정을 잠그지 않는다."""
    body = {"email": "gate-ip@example.test", "password": "wrong-password"}
    login = "/api/v1/auth/login"
    local = [api.post(login, data=body).status for _ in range(6)]
    assert local == [401] * 5 + [429]
    other = f"http://{socket.gethostbyname(socket.gethostname())}"
    assert "127.0." not in other
    assert api.post(other + login, data=body).status == 401


@pytest.mark.parametrize("path", ["/learners/", "/learners/no-such"])
def test_gate_menu_and_body_agree_on_location(page, path):
    """본문이 없는 주소라고 하면서 메뉴가 그 화면을 현재 위치로 표시하면 안 된다."""
    page.goto(path)
    fill(page, "r1@example.test")
    submit(page)
    menu = page.get_by_role("navigation")
    expect(menu).to_be_visible()
    title = page.locator("main h1")
    current = menu.locator("[aria-current=page]")
    missing = title.inner_text() == "없는 주소예요"
    expect(current).to_have_count(0 if missing else 1)


def test_gate_next_keeps_other_filters_and_drops_every_token(page):
    """대소문자·중복·인코딩한 이름의 토큰을 모두 지우고 나머지 조건은 그대로 돌려준다."""
    page.goto(
        "/learners?band=HIGH&ID_Token=s1&%74oken=s2&token=s3&q=%EA%B0%80+b%26c"
        "&band=WATCH#access_token=s4"
    )
    expect(page).to_have_url(re.compile(r"/login\?next="))
    assert not re.search(r"s[1-4]", page.url)
    fill(page, "r1@example.test")
    submit(page)
    expect(page.locator("main h1")).to_have_text("학습자")
    query = parse_qs(urlsplit(page.url).query)
    assert query == {"band": ["HIGH", "WATCH"], "q": ["가 b&c"]}


def test_gate_locks_expire_one_by_one(page):
    """먼저 풀린 계정이 나중에 잠긴 계정의 제한을 함께 풀거나 늘리면 안 된다."""
    waits = iter(["10", "30"])
    page.clock.install()
    page.route(
        LOGIN,
        lambda route: route.fulfill(
            status=429,
            headers={"Retry-After": next(waits)},
            json={"code": "RATE_LIMITED"},
        ),
    )
    page.goto("/login")
    button = page.get_by_role("button", name="로그인")
    for name in ("first", "second"):
        fill(page, f"{name}@example.test")
        submit(page)
        # "확인하는 중"도 비활성이므로 잠금 표시까지 기다린다.
        expect(button).to_contain_text("초 뒤")
        expect(button).to_be_disabled()
    page.clock.run_for(12_000)
    expect(button).to_be_disabled()
    page.get_by_label("이메일").fill("first@example.test")
    expect(button).to_be_enabled()
    page.clock.run_for(20_000)
    page.get_by_label("이메일").fill("second@example.test")
    expect(button).to_be_enabled()


@pytest.mark.parametrize("status, code", [(401, "INVALID_CREDENTIALS"), (429, "X")])
def test_gate_late_failure_does_not_steal_typing(page, status, code):
    """응답을 기다리며 이메일을 고치는 중이면 글자가 비밀번호 칸으로 가면 안 된다."""
    held = []
    page.route(LOGIN, held.append)
    page.goto("/login")
    fill(page, "first@example.test")
    with page.expect_request(LOGIN):
        submit(page)
    email = page.get_by_label("이메일")
    email.press("Control+a")
    page.keyboard.type("second@")
    headers = {"Retry-After": "30"} if status == 429 else {}
    held[0].fulfill(status=status, headers=headers, json={"code": code})
    expect(page.get_by_role("button", name="로그인")).to_be_enabled()
    page.keyboard.type("example.test")
    expect(email).to_have_value("second@example.test")
    expect(page.get_by_label("비밀번호")).to_have_value(PASSWORD)


@pytest.mark.parametrize("field", ["이메일", "비밀번호"])
def test_gate_failure_moves_focus_to_password(page, field):
    """엔터로 제출하고 그대로 기다렸으면 실패 뒤 비밀번호 칸에서 이어 쓴다."""
    page.goto("/login")
    fill(page, "nobody@example.test", "wrong-password")
    page.get_by_label(field).press("Enter")
    expect(page.get_by_role("alert")).to_be_visible()
    expect(page.get_by_label("비밀번호")).to_be_focused()


def test_gate_typing_after_enter_keeps_focus(page):
    """이메일 칸에서 엔터로 제출하고 그 칸을 계속 고쳐도 글자가 옮겨 가지 않는다."""
    held = []
    page.route(LOGIN, held.append)
    page.goto("/login")
    fill(page, "first@example.test")
    email = page.get_by_label("이메일")
    with page.expect_request(LOGIN):
        email.press("Enter")
    email.press("Control+a")
    page.keyboard.type("second@")
    held[0].fulfill(status=401, json={"code": "INVALID_CREDENTIALS"})
    expect(page.get_by_role("alert")).to_be_visible()
    page.keyboard.type("example.test")
    expect(email).to_have_value("second@example.test")


def test_gate_click_failure_moves_focus_to_password(page):
    """버튼으로 제출하고 기다렸으면 429 뒤에도 비밀번호 칸에서 이어 쓴다."""
    page.route(
        LOGIN,
        lambda route: route.fulfill(
            status=429, headers={"Retry-After": "30"}, json={"code": "X"}
        ),
    )
    page.goto("/login")
    fill(page, "first@example.test")
    submit(page)
    expect(page.get_by_label("비밀번호")).to_be_focused()


def test_gate_lock_survives_clock_correction(page):
    """잠긴 동안 PC 시계를 한 시간 되돌려도 남은 시간만 지나면 풀린다."""
    page.clock.install()
    page.route(
        LOGIN,
        lambda route: route.fulfill(
            status=429, headers={"Retry-After": "10"}, json={"code": "X"}
        ),
    )
    page.goto("/login")
    fill(page, "first@example.test")
    submit(page)
    button = page.get_by_role("button", name="로그인")
    expect(button).to_contain_text("초 뒤")
    page.clock.set_system_time(page.evaluate("Date.now()") / 1000 - 3600)
    page.clock.run_for(12_000)
    expect(button).to_be_enabled()


def test_gate_api_redirect_keeps_port():
    """로컬 웹 포트가 80이 아니어도 API 리다이렉트가 같은 출처에 머문다."""
    connection = http.client.HTTPConnection("localhost", 80, timeout=5)
    connection.request("GET", "/api/v1/me/", headers={"Host": "localhost:18081"})
    response = connection.getresponse()
    connection.close()
    assert response.status == 307
    assert response.headers["Location"] == "http://localhost:18081/api/v1/me"
