"""W1 화면 기반과 로그인. 응답 지연과 연결 실패만 가로채고 나머지는 실제 서버로 확인한다."""

import re

import pytest
from playwright.sync_api import expect

PASSWORD = "local-demo"
WRONG = "이메일이나 비밀번호가 맞지 않아요. 다시 확인해 주세요."
EXPIRED = "로그인 시간이 끝났어요. 다시 로그인하면 보던 화면으로 돌아가요."
DENIED = "이 화면을 볼 권한이 없어요."
PICK = "기관을 선택해 주세요."
LOGIN = "**/api/v1/auth/login"
ORGS = "**/config/organizations"
# 메뉴 이름과 주소는 화면계약_v2 §6(D2.2)을 따른다.
MENUS = {
    "r1": ["홈", "학습자", "강의", "보고서", "학습 자료"],
    "p1": ["홈", "학습자", "강의", "보고서", "학습 자료"],
    "admin": ["강의", "보고서", "AI 사용 기록", "학습 자료"],
}
SCREENS = {
    "/home": "홈",
    "/learners": "학습자",
    "/courses": "강의",
    "/reports": "보고서",
    "/reports/approvals": "승인할 보고서",
    "/reports/history": "지난 기록",
    "/settings/imports": "받아온 자료",
    "/settings/quality": "자료 상태",
    "/llm-logs": "AI 사용 기록",
}
ALLOWED = {
    "r1": {"홈", "학습자", "강의", "보고서", "지난 기록", "받아온 자료", "자료 상태"},
    "p1": {"홈", "학습자", "강의", "보고서", "승인할 보고서", "지난 기록", "자료 상태"},
    "admin": {"강의", "보고서", "지난 기록", "자료 상태", "AI 사용 기록"},
}
# 화면 제목이 이름과 다른 화면(시안).
HEADINGS = {"홈": "오늘 확인할 것"}
# 첫 화면. 홈 API가 없는 관리자는 이력이다.
FIRST = {"r1": "홈", "p1": "홈", "admin": "지난 기록"}


def fill(page, name, password=PASSWORD):
    page.get_by_label("이메일").fill(f"{name}@example.test")
    page.get_by_label("비밀번호").fill(password)


def submit(page):
    page.get_by_role("button", name="로그인").click()


def sign_in(page, name, path="/login"):
    page.goto(path)
    fill(page, name)
    submit(page)
    expect(page.get_by_role("navigation", name="주 메뉴")).to_be_visible()


def title(page):
    return page.locator("main h1")


def heading(name, label):
    """관리자는 기관을 고르기 전이고 권한이 없으면 안내 화면이라 화면 이름을 쓴다."""
    allowed = name != "admin" and label in ALLOWED[name]
    return HEADINGS.get(label, label) if allowed else label


def token(api, name):
    body = {"email": f"{name}@example.test", "password": PASSWORD}
    response = api.post("/api/v1/auth/login", data=body)
    assert response.status == 200
    return {"Authorization": f"Bearer {response.json()['accessToken']}"}


def refuse(page, pattern, status, code):
    body = {
        "code": code,
        "message": "",
        "field": None,
        "requestId": "00000000-0000-4000-8000-000000000001",
    }
    page.route(pattern, lambda route: route.fulfill(status=status, json=body))


# T1 로그인·제한·만료


def test_t1_login_keeps_token_in_memory(page):
    with page.expect_response(LOGIN) as login:
        sign_in(page, "r1")
    expect(page).to_have_url(re.compile("/home$"))
    assert login.value.json()["account"]["orgId"] == "O1"
    expect(page.get_by_text("교육자", exact=True)).to_be_visible()
    expect(page.get_by_role("navigation", name="주 메뉴")).not_to_contain_text("O1")
    stored = page.evaluate(
        "JSON.stringify([{...localStorage}, {...sessionStorage}, document.cookie])"
    )
    assert stored == '[{},{},""]'
    page.reload()
    expect(page).to_have_url(re.compile(r"/login\?next=%2Fhome$"))
    expect(page.get_by_text(EXPIRED)).to_have_count(0)


@pytest.mark.parametrize("name", ["nobody", "inactive", "r2"])
def test_t1_failure_does_not_tell_why(page, name):
    page.goto("/login")
    fill(page, name, "wrong-password")
    submit(page)
    expect(page.get_by_role("alert")).to_have_text(WRONG)
    expect(page.get_by_label("이메일")).to_have_value(f"{name}@example.test")
    expect(page.get_by_label("비밀번호")).to_have_value("wrong-password")
    expect(page.get_by_label("비밀번호")).to_be_focused()


def test_t1_empty_fields_are_named_without_request(page):
    sent = []
    page.on("request", lambda r: sent.append(r.url) if "/auth/login" in r.url else None)
    page.goto("/login")
    submit(page)
    email = page.get_by_label("이메일")
    expect(email).to_be_focused()
    expect(email).to_have_accessible_description("이메일을 입력해 주세요.")
    expect(page.get_by_label("비밀번호")).to_have_accessible_description(
        "비밀번호를 입력해 주세요."
    )
    email.fill("not-an-email")
    submit(page)
    expect(email).to_have_accessible_description("이메일 형식을 확인해 주세요.")
    assert sent == []


def test_t1_repeated_submit_sends_one_request(page):
    held = []
    page.route(LOGIN, held.append)
    page.goto("/login")
    fill(page, "r1")
    with page.expect_request(LOGIN):
        submit(page)
    button = page.get_by_role("button", name="로그인")
    expect(button).to_be_disabled()
    expect(button).to_contain_text("확인하는 중")
    button.dispatch_event("click")
    page.get_by_label("비밀번호").press("Enter")
    page.locator("form").evaluate("form => form.requestSubmit()")
    held[0].continue_()
    expect(title(page)).to_have_text(HEADINGS["홈"])
    assert len(held) == 1


def test_t1_rate_limit_counts_down(page):
    page.clock.install()
    page.goto("/login")
    fill(page, "limited", "wrong-password")
    for _ in range(5):
        with page.expect_response(LOGIN) as refused:
            submit(page)
        assert refused.value.status == 401
        expect(page.get_by_role("button", name="로그인")).to_be_enabled()
    with page.expect_response(LOGIN) as limited:
        submit(page)
    assert limited.value.status == 429
    wait = int(limited.value.headers["retry-after"])
    alert = page.get_by_role("alert")
    expect(alert).to_contain_text(f"{wait}초 뒤에 다시 시도해 주세요.")
    expect(alert).not_to_contain_text("5회")
    button = page.get_by_role("button", name="로그인")
    expect(button).to_be_disabled()
    # 제한은 계정별이라 다른 계정은 막지 않는다.
    page.get_by_label("이메일").fill("p2@example.test")
    expect(button).to_be_enabled()
    page.get_by_label("이메일").fill("Limited@example.test ")
    expect(button).to_be_disabled()
    page.clock.run_for((wait + 1) * 1000)
    expect(button).to_be_enabled()
    expect(alert).to_have_count(0)


def test_t1_forwarded_header_cannot_reset_limit(api):
    body = {"email": "spoof@example.test", "password": "wrong-password"}
    codes = [
        api.post(
            "/api/v1/auth/login",
            data=body,
            headers={"X-Forwarded-For": f"203.0.113.{n}"},
        ).status
        for n in range(6)
    ]
    assert codes == [401] * 5 + [429]


@pytest.mark.parametrize(
    "failure, message",
    [
        (lambda r: r.abort(), "서버에 연결하지 못했어요."),
        (
            lambda r: r.fulfill(status=502, body="<html>bad gateway</html>"),
            "요청을 처리하지 못했어요.",
        ),
        (
            lambda r: r.fulfill(status=200, json={"accessToken": 1}),
            "요청을 처리하지 못했어요.",
        ),
    ],
    ids=["offline", "gateway", "malformed"],
)
def test_t1_transport_failure_is_recoverable(page, failure, message):
    page.route(LOGIN, failure)
    page.goto("/login")
    fill(page, "r1")
    submit(page)
    expect(page.get_by_role("alert")).to_contain_text(message)
    page.unroute(LOGIN)
    submit(page)
    expect(title(page)).to_have_text(HEADINGS["홈"])


@pytest.mark.parametrize("skew", [-3600, 0, 3600], ids=["slow", "exact", "fast"])
def test_t1_expiry_returns_to_same_screen(page, skew):
    """브라우저 시계가 한 시간 틀려도 발급 15분 뒤에 끝난다."""
    page.goto("/login")
    page.clock.install(time=page.evaluate("Date.now()") / 1000 + skew)
    page.goto("/learners?type=RETURN")
    fill(page, "r1")
    submit(page)
    expect(title(page)).to_have_text("학습자")
    page.clock.run_for(14 * 60 * 1000 + 50_000)
    expect(title(page)).to_have_text("학습자")
    page.clock.run_for(15_000)
    expect(page.get_by_text(EXPIRED)).to_be_visible()
    expect(page.get_by_role("navigation")).to_have_count(0)
    expect(page.get_by_label("이메일")).to_be_focused()
    fill(page, "r1")
    submit(page)
    expect(title(page)).to_have_text("학습자")
    expect(page).to_have_url(re.compile(r"/learners\?type=RETURN$"))


def test_t1_logout_leaves_nothing_behind(page):
    sign_in(page, "r1", "/reports/history")
    page.get_by_role("link", name="보고서", exact=True).click()
    expect(title(page)).to_have_text("보고서")
    page.get_by_role("button", name="로그아웃").click()
    expect(page).to_have_url(re.compile("/login$"))
    expect(page.get_by_text(EXPIRED)).to_have_count(0)
    page.go_back()
    expect(page).to_have_url(re.compile("/login$"))
    expect(page.get_by_role("navigation")).to_have_count(0)


# T2 역할별 메뉴와 직접 URL


@pytest.mark.parametrize("name", MENUS)
def test_t2_menu_matches_role(page, name):
    sign_in(page, name)
    menu = page.get_by_role("navigation", name="주 메뉴")
    names = [
        re.sub(r"\s*// \d\d$", "", text)
        for text in menu.get_by_role("link").all_inner_texts()
    ]
    assert names == MENUS[name]
    # 설정은 볼 수 있는 첫 화면을 연다.
    settings = "받아온 자료" if name == "r1" else "자료 상태"
    # 첫 화면이 이미 홈이라 홈은 마지막에 누른다.
    for label in [*MENUS[name][1:], MENUS[name][0]]:
        screen = settings if label == "학습 자료" else label
        link = menu.get_by_role("link", name=label)
        link.click()
        expect(title(page)).to_have_text(heading(name, screen))
        expect(title(page)).to_be_focused()
        expect(link).to_have_attribute("aria-current", "page")
        assert page.title() == f"EduPulse · {screen}"


@pytest.mark.parametrize("name", MENUS)
def test_t2_direct_url_is_blocked_by_role(page, name):
    for path, label in SCREENS.items():
        if name == "admin" and path == "/home":
            continue  # 관리자는 로그인하면 이력으로 간다. 아래에서 따로 본다.
        page.goto(path)
        expect(page).to_have_url(re.compile(r"/login\?next="))
        fill(page, name)
        submit(page)
        expect(page.get_by_role("navigation", name="주 메뉴")).to_be_visible()
        expect(title(page)).to_have_text(heading(name, label))
        assert page.url.endswith(path)
        allowed = label in ALLOWED[name]
        expect(page.get_by_text(DENIED)).to_have_count(0 if allowed else 1)
        expect(page.get_by_text("아직 준비 중인 화면이에요.")).to_have_count(0)
        if not allowed:
            first = FIRST[name]
            go = "지난 기록으로 가기" if name == "admin" else "홈으로 가기"
            page.get_by_role("link", name=go).click()
            expect(title(page)).to_have_text(heading(name, first))


def test_t2_trailing_slash_becomes_one_address(page):
    sign_in(page, "r1", "/reports/history/?reportId=x")
    expect(title(page)).to_have_text("지난 기록")
    expect(page).to_have_url(re.compile(r"/reports/history\?reportId=x$"))


def test_t2_unknown_url_and_unsafe_next(page):
    sign_in(page, "r1", "/no-such-screen")
    expect(title(page)).to_have_text("없는 주소예요")
    for target in ("//evil.example/x", "https://evil.example", "/\\evil.example"):
        page.goto("/login")
        page.goto("/login?next=" + target)
        fill(page, "r1")
        submit(page)
        expect(title(page)).to_have_text(HEADINGS["홈"])
        expect(page).to_have_url(re.compile("^http://localhost(:[0-9]+)?/home$"))


def test_t2_api_boundary_through_web(api, no_effects):
    batches = "/api/v1/orgs/{}/batches"
    r1 = token(api, "r1")
    assert api.get(batches.format("O1"), headers=r1).status == 200
    query = "?from=2025-01-01T00:00:00Z&until=2025-02-01T00:00:00Z"
    with no_effects():
        assert api.get(batches.format("O1")).status == 401
        other = api.get(batches.format("O2"), headers=r1)
        assert (other.status, other.json()["code"]) == (404, "NOT_FOUND")
        logs = api.get("/api/v1/orgs/O1/llm-calls" + query, headers=r1)
        assert (logs.status, logs.json()["code"]) == (403, "FORBIDDEN")


def test_t2_organizations_only_for_admin(api, no_effects):
    path = "/config/organizations"
    bad = {"Authorization": "Bearer bad"}
    for headers, status, code in [
        ({}, 401, "INVALID_TOKEN"),
        (bad, 401, "INVALID_TOKEN"),
        (token(api, "r1"), 403, "FORBIDDEN"),
        (token(api, "p2"), 403, "FORBIDDEN"),
    ]:
        with no_effects():
            response = api.get(path, headers=headers)
        assert (response.status, response.json()["code"]) == (status, code)
        assert "O2" not in response.text()
    response = api.get(path, headers=token(api, "admin"))
    assert response.status == 200
    assert response.json() == {"items": ["O1", "O2"]}
    assert response.headers["cache-control"] == "no-store"


def test_t2_page_headers_and_sample_route(api, no_effects):
    page = api.get("/home")
    assert page.status == 200
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert page.headers["cache-control"] == "no-cache"
    r1 = token(api, "r1")
    with no_effects():
        sample = api.post("/_d0/orgs/O1/tickets", data={}, headers=r1)
        assert sample.status == 405
        assert api.get("/api/other").status == 404


# T3 기관 선택과 이전 자료 폐기


def test_t3_admin_chooses_organization(page):
    sign_in(page, "admin")
    select = page.get_by_label("기관 선택")
    expect(select).to_have_value("")
    expect(page.locator("main")).to_contain_text(PICK)
    select.focus()
    select.select_option("O1")
    expect(page.locator("main")).not_to_contain_text(PICK)
    told = page.get_by_role("navigation").get_by_role("status")
    expect(told).to_have_text("지금 보는 기관: O1")
    expect(select).to_be_focused()
    page.get_by_role("link", name="지난 기록").click()
    select.select_option("O2")
    expect(told).to_have_text("지금 보는 기관: O2")
    expect(page.locator("main")).not_to_contain_text("O1")
    expect(title(page)).to_have_text("지난 기록")


def test_t3_staff_cannot_choose(page):
    asked = []
    page.on("request", lambda r: asked.append(r.url) if "/config/" in r.url else None)
    with page.expect_response(LOGIN) as login:
        sign_in(page, "p1")
    expect(page.get_by_label("기관 선택")).to_have_count(0)
    assert login.value.json()["account"]["orgId"] == "O1"
    expect(page.get_by_text("교육 관리자", exact=True)).to_be_visible()
    expect(page.get_by_role("navigation", name="주 메뉴")).not_to_contain_text("O1")
    assert asked == []


def test_t3_organization_list_failure_and_retry(page):
    refuse(page, ORGS, 500, "INTERNAL_ERROR")
    sign_in(page, "admin")
    retry = page.get_by_role("button", name="다시 불러오기")
    expect(retry).to_be_visible()
    expect(
        page.get_by_text("기관 목록을 불러오지 못했어요.", exact=False)
    ).to_be_visible()
    page.unroute(ORGS)
    page.route(ORGS, lambda route: route.fulfill(json={"items": []}))
    retry.click()
    expect(page.get_by_text("볼 수 있는 기관이 없어요.", exact=False)).to_be_visible()


def test_t3_unauthorized_response_ends_session(page):
    refuse(page, ORGS, 401, "INVALID_TOKEN")
    page.goto("/llm-logs")
    fill(page, "admin")
    submit(page)
    expect(page.get_by_text(EXPIRED)).to_be_visible()
    expect(page).to_have_url(re.compile(r"/login\?next=%2Fllm-logs$"))
    page.unroute(ORGS)
    fill(page, "admin")
    submit(page)
    expect(title(page)).to_have_text("AI 사용 기록")


@pytest.mark.parametrize("name, kept", [("admin", True), ("r2", False)])
def test_t3_relogin_restores_only_same_account(page, name, kept):
    page.clock.install()
    sign_in(page, "admin", "/reports/history")
    page.get_by_label("기관 선택").select_option("O1")
    page.clock.run_for(15 * 60 * 1000 + 5000)
    expect(page.get_by_text(EXPIRED)).to_be_visible()
    fill(page, name)
    with page.expect_response(LOGIN) as login:
        submit(page)
    if kept:
        expect(title(page)).to_have_text("지난 기록")
        expect(page.get_by_label("기관 선택")).to_have_value("O1")
    else:
        expect(title(page)).to_have_text(HEADINGS["홈"])
        assert login.value.json()["account"]["orgId"] == "O2"
        expect(page.get_by_text("교육자", exact=True)).to_be_visible()
        expect(page.get_by_role("navigation", name="주 메뉴")).not_to_contain_text("O2")
        expect(page.get_by_text("O1")).to_have_count(0)


@pytest.mark.parametrize("viewport", [360, 768, 1440], indirect=True)
def test_t3_fits_width_and_keyboard(page, viewport):
    fits = "document.documentElement.scrollWidth <= innerWidth"
    page.goto("/login")
    assert page.evaluate(fits)
    expect(page.get_by_label("이메일")).to_be_focused()
    page.keyboard.type("admin@example.test")
    page.keyboard.press("Tab")
    page.keyboard.type(PASSWORD)
    page.keyboard.press("Enter")
    expect(title(page)).to_have_text("지난 기록")
    assert page.evaluate(fits)
    expect(page.get_by_role("button", name="로그아웃")).to_be_visible()
    if viewport < 1000:
        small = page.locator("a:visible, button:visible, select:visible").evaluate_all(
            "els => els.filter(e => e.offsetHeight < 44).map(e => e.outerHTML)"
        )
        assert small == []
