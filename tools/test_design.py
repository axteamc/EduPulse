"""Run with pytest tools/test_design.py and Playwright + Chrome."""

from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

APP = Path(__file__).resolve().parents[1] / "docs/design/app"


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw, pw.chromium.launch(channel="chrome") as chromium:
        yield chromium


@pytest.fixture
def page(browser):
    p = browser.new_page(
        has_touch=True, viewport={"width": 375, "height": 800}, reduced_motion="reduce"
    )
    p.set_default_timeout(2000)
    p.route("https://**/*", lambda route: route.abort())
    errors = []
    p.on("pageerror", lambda error: errors.append(str(error)))
    yield p
    p.close()
    assert not errors


def visit(page, name):
    page.goto((APP / f"{name}.html").as_uri())


@pytest.mark.parametrize(
    "name",
    [
        "dashboard",
        "diagnostics",
        "history",
        "imports",
        "llm",
        "login",
        "quality",
        "report",
        "reports",
        "risk",
    ],
)
def test_touch(page, name):
    visit(page, name)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not page.locator(
        "button:visible,input:visible,select:visible,a:visible"
    ).evaluate_all(
        "els=>els.filter(e=>e.offsetHeight<44).map(e=>e.outerHTML.slice(0,80))"
    )


@pytest.mark.parametrize("name", ["llm", "history", "diagnostics"])
def test_switch(page, name):
    visit(page, name)
    if name == "llm":
        page.locator("#tb button").first.click()
        assert page.locator(".safe-row").count()
    page.select_option("#orgSel", "O2")
    assert "BT–0041" not in page.locator("body").inner_text()
    assert not page.locator("main tbody tr,main .safe-row").count()
    assert "O2" in page.locator("main").inner_text()
    page.select_option("#orgSel", "O1")
    expect(page.locator("main")).to_contain_text(
        "BT–0041" if name == "diagnostics" else "02.24"
    )


@pytest.mark.parametrize("name", ["llm", "history"])
def test_period(page, name):
    visit(page, name)
    page.fill("#ut", "2025-02-24")
    assert "02.24" not in page.inner_text("#tb")
    page.fill("#ut", "2025-02-25")
    assert "02.24" in page.inner_text("#tb")
    page.fill("#ut", "2025-06-01")
    assert not page.locator("#tb .k").count()
    assert "90" in page.inner_text("#tb")


def test_conflict(page):
    visit(page, "report")
    page.fill("#bd", "내가 쓴 본문")
    assert page.is_disabled("[data-a=approve]")
    page.click("#confBtn")
    assert page.is_disabled("#saveBtn")
    assert "내가 쓴 본문" == page.input_value("#bd")
    assert page.inner_text("#latest").strip()
    page.click("#confClose")
    page.click("#saveBtn")
    assert "v4" in page.inner_text("#ver")
    page.click("[data-a=approve]")
    assert page.locator(".app").evaluate("el=>el.inert")
    page.keyboard.press("Escape")
    assert page.is_hidden("#mbg")
    assert page.inner_text("#who") == "PENDING"


def test_audit_target(page):
    visit(page, "history")
    page.click(".band a")
    assert "RP–0204" in page.inner_text(".bar")
    page.click("[data-a=recA]")
    ref = "<b>확인</b>"
    page.fill("#ev", ref)
    page.click("#recOk")
    assert ref in page.inner_text("#mmeta")
    page.click("#mok")
    assert ref in page.inner_text("#log")
    assert page.inner_text("#who") == "SENT"


def test_draft(page):
    visit(page, "reports")
    page.locator(".rw").filter(has_text="RP–0215").click()
    assert "RP–0215" in page.inner_text(".bar")
    assert "U-1012" in page.inner_text(".rcp")
    assert page.inner_text("#who") == "DRAFT"
    page.fill("#bd", "활동 12일")
    assert page.is_disabled("#saveBtn")
    assert page.is_disabled("[data-a=submit]")


def test_rate_limit(page):
    visit(page, "login")
    page.clock.install()
    for _ in range(5):
        page.click("#go")
    assert page.is_disabled("#go")
    page.clock.fast_forward(60000)
    assert page.is_enabled("#go")


def test_summary(page):
    visit(page, "llm")
    assert "0.05786400" in page.inner_text(".big+small")
    page.fill("#fr", "2025-02-24")
    assert "0.02890200" in page.inner_text(".big+small")
    assert page.locator(".grid2 b").all_inner_texts() == ["2", "5,602", "806", "0"]


def test_quality_role(page):
    visit(page, "quality")
    page.click("#rl [data-r=P]")
    assert page.is_visible("#issDeny")
    assert not page.locator("#is tr,nav [href='imports.html']").count()
    page.click("#rl [data-r=M]")
    assert page.is_visible("#orgSel")
    assert page.locator("#is tr").count()


def test_import_lock(page):
    visit(page, "imports")
    page.click("#dr")
    page.click("#go")
    assert page.is_disabled("#dr") and page.is_disabled("#go")
    expect(page.locator("#jobs .t").first).to_contain_text("BT–0042 · 성공")


def test_generated(page):
    visit(page, "reports")
    page.click("#nk [data-k=LEARNING_CARD]")
    page.click("#go")
    page.click("#gm a")
    assert "RP–0219" in page.inner_text(".bar")
    assert "U-1012" in page.inner_text(".rcp")
    assert page.inner_text("#who") == "DRAFT"


def test_unknown(page):
    visit(page, "report")
    page.click("[data-a=approve]")
    page.click("#mok")
    page.click("[data-p=UNKNOWN]")
    page.click("[data-a=send]")
    page.click("#mok")
    expect(page.locator("#dls")).to_have_text("UNKNOWN")
    assert not page.locator("[data-a=retry]").count()
    page.click("[data-r=M]")
    assert page.is_visible("[data-a=recA]")
    page.select_option("#orgSel", "O2")
    assert "RP–0218" not in page.inner_text("body")


def test_course_pages(page):
    source = (APP / "dashboard.html").read_text(encoding="utf-8")
    source = source.replace(
        "const C=[", "const C=[...Array.from({length:27},(_,i)=>['C-'+i,1,2,3,4,5]),"
    )
    page.route(
        "http://fixture.test/dashboard.html",
        lambda r: r.fulfill(body=source, content_type="text/html"),
    )
    for asset in ["ep.css", "ep.js"]:
        page.route(
            "http://fixture.test/" + asset,
            lambda r, *, file=asset: r.fulfill(path=APP / file),
        )
    page.goto("http://fixture.test/dashboard.html")
    assert page.locator("#cs tr").count() == 30
    page.click(".foot button")
    assert page.locator("#cs tr").count() == 31
    assert page.is_disabled(".foot button")
    page.click("[data-w='02.10']")
    assert page.locator("#cs tr").count() == 30
    assert "30 / 31" in page.inner_text(".foot")
