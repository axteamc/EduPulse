"""화면 시험 공용 fixture. 실제 웹·API·DB에 붙는 브라우저이고 주소는 check.py가 띄운 웹 컨테이너의 localhost다.

tools/check.py의 run_browser가 pytest 플러그인으로 등록한다. conftest에서 다시 가져오지 않는다.
"""

import os

import pytest
from playwright.sync_api import expect, sync_playwright

from tests.support.effects import OWNER_DB as OWNER_DB
from tests.support.effects import unchanged_database

BASE = os.environ.get("WEB_URL", "http://localhost")
expect.set_options(timeout=5000)


@pytest.fixture
def no_effects():
    return unchanged_database


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as pw, pw.chromium.launch() as chromium:
        yield chromium


@pytest.fixture
def context(browser, viewport):
    ctx = browser.new_context(
        base_url=BASE,
        locale="ko-KR",
        viewport={"width": viewport, "height": 900 if viewport >= 1000 else 640},
        has_touch=viewport < 1000,
        is_mobile=viewport < 1000,
        reduced_motion="reduce",
    )
    ctx.set_default_timeout(5000)
    yield ctx
    ctx.close()


@pytest.fixture
def viewport(request):
    """parametrize(indirect)로 폭을 준다. 1000px 미만은 터치 기기로 연다."""
    return getattr(request, "param", 1440)


@pytest.fixture
def page(context):
    p = context.new_page()
    errors = []
    p.on("pageerror", lambda error: errors.append(str(error)))
    yield p
    assert errors == []


@pytest.fixture
def api(context):
    """웹 서버를 거쳐 실제 API를 부른다. 화면과 같은 주소를 쓴다."""
    return context.request
