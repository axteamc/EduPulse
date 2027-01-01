"""W4 화면 시험이 같이 쓰는 자료·조작·위치."""

import json
import re
import threading
import time
from uuid import uuid4

import psycopg
from playwright.sync_api import expect

from tests.support.orgs import PASSWORD, Org, rows
from tests.support.reports import add_report
from tests.support.screens import OWNER_DB
from tests.support.w3 import confirm, sign_in

DELIVERY = re.compile(r"/deliveries/[0-9a-f-]{36}$")
SEND = re.compile(r"/reports/[0-9a-f-]{36}/send$")
RETRY = re.compile(r"/deliveries/[0-9a-f-]{36}/retry$")
RECONCILE = re.compile(r"/deliveries/[0-9a-f-]{36}/reconcile$")
AUDIT = re.compile(r"/audit\?")
SUMMARY = re.compile(r"/audit/summary\?")
CALLS = re.compile(r"/llm-calls\?")
USAGE = re.compile(r"/llm-usage\?")
ORGS = "**/config/organizations"
WORKER = 20_000


def box(page):
    return page.get_by_role("region", name="보내기", exact=True)


def press(page, name):
    return box(page).get_by_role("button", name=re.compile(f"^{re.escape(name)}"))


def result(page):
    return page.get_by_test_id("delivery-outcome")


def step(page):
    return page.locator("[aria-current=step]")


def call(api, who, method, path, body=None):
    """화면 밖의 다른 사람이 같은 API를 부른다."""
    login = api.post(
        "/api/v1/auth/login",
        data={"email": f"{who}@example.test", "password": PASSWORD},
    )
    headers = {
        "Authorization": "Bearer " + login.json()["accessToken"],
        "Idempotency-Key": str(uuid4()),
    }
    r = api.fetch(f"/api/v1/orgs/{path}", method=method, headers=headers, data=body)
    assert r.ok, r.text()
    return r.json()


def approved(api, desk) -> str:
    """승인 API로 진짜 지문을 만든 리포트. v3이다."""
    report = add_report(desk.org, desk.batch, desk.mail, status="PENDING", version=2)
    path = f"{desk.org.id}/reports/{report}/approve"
    call(api, desk.org.approver, "POST", path, {"version": 2})
    return report


def wait_state(report: str, state: str) -> None:
    query = "SELECT state FROM deliveries WHERE report_id=%s"
    deadline = time.monotonic() + WORKER / 1000
    while rows(query, report) != [(state,)]:
        assert time.monotonic() < deadline, f"발송이 {state}가 되지 않았다"
        threading.Event().wait(0.1)


def failed(api, desk) -> str:
    """접수까지 화면과 같은 API로 하고 워커가 확정 실패시킨 리포트. v5이다."""
    report = approved(api, desk)
    path = f"{desk.org.id}/reports/{report}/send"
    call(api, desk.org.approver, "POST", path, {"version": 3})
    wait_state(report, "FAILED")
    return report


def unknown(api, desk) -> str:
    """보내던 워커가 멈춰 임대가 끝난 발송. 워커가 결과 불명으로 바꾼다. v4이다."""
    report = approved(api, desk)
    delivery = uuid4()
    with psycopg.connect(OWNER_DB) as db:
        db.execute(
            """INSERT INTO deliveries (org_id,id,report_id,requested_by,approval_hash,
            state,created_at,lease_until)
            SELECT org_id,%s,id,approved_by,approval_hash,'SENDING',
                   now()-interval '3 min',now()-interval '1 min'
            FROM reports WHERE id=%s""",
            (delivery, report),
        )
        db.execute(
            """INSERT INTO delivery_attempts (org_id,delivery_id,attempt_no,started_at,outcome)
            VALUES (%s,%s,1,now()-interval '2 min','SENDING')""",
            (desk.org.id, delivery),
        )
    wait_state(report, "UNKNOWN")
    return report


def add_attempts(report: str, *numbers: int) -> None:
    with psycopg.connect(OWNER_DB) as db:
        for number in numbers:
            db.execute(
                """INSERT INTO delivery_attempts (org_id,delivery_id,attempt_no,started_at,
                ended_at,outcome,error_code)
                SELECT d.org_id,d.id,%s,r.updated_at,r.updated_at,'FAILED','REJECTED'
                FROM deliveries d JOIN reports r ON r.org_id=d.org_id AND r.id=d.report_id
                WHERE d.report_id=%s""",
                (number, report),
            )


def stored(report: str) -> tuple:
    """(발송 수, 발송 상태, 시도 수, 리포트 상태, 버전)"""
    return rows(
        """SELECT (SELECT count(*) FROM deliveries WHERE report_id=r.id),
        (SELECT state FROM deliveries WHERE report_id=r.id),
        (SELECT count(*) FROM delivery_attempts a JOIN deliveries d
          ON d.org_id=a.org_id AND d.id=a.delivery_id WHERE d.report_id=r.id),
        r.status, r.version FROM reports r WHERE id=%s""",
        report,
    )[0]


def audits(report: str, action: str) -> int:
    query = "SELECT count(*) FROM report_audit_logs WHERE report_id=%s AND action=%s"
    return rows(query, report, action)[0][0]


def add_audit(
    org: Org,
    report: str,
    version: int,
    at: str,
    *,
    action: str = "EDIT",
    before: str | None = "DRAFT",
    after: str = "DRAFT",
    reason: str | None = None,
) -> None:
    with psycopg.connect(OWNER_DB) as db:
        db.execute(
            """INSERT INTO report_audit_logs (org_id,report_id,version,actor_id,action,
            before_status,after_status,reason,request_id,body_hash,recorded_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                *(org.id, report, version, org.creator, action, before, after),
                *(reason, uuid4(), "a" * 64, at),
            ),
        )


def add_call(
    org: Org,
    report: str,
    at: str,
    *,
    tokens: tuple[int, int] = (1000, 500),
    prices: tuple[str | None, str | None] = ("1", "2"),
    result: str = "OK",
    error: str | None = None,
    output: str | None = '{"summary":"마스킹한 요약"}',
) -> str:
    key = str(uuid4())
    with psycopg.connect(OWNER_DB) as db:
        db.execute(
            """INSERT INTO llm_call_logs (org_id,id,generation_id,request_id,provider,model,
            template_version,prompt_digest,safe_input,safe_output,tokens_in,tokens_out,
            price_in,price_out,started_at,latency_ms,result,error_code)
            SELECT org_id,%s,generation_id,%s,'demo','model-a','summary-v3',%s,
                   '[MASKED] week=2025-02-17',%s,%s,%s,%s,%s,%s,4210,%s,%s
            FROM reports WHERE id=%s""",
            (
                *(key, uuid4(), "b" * 64, output, *tokens, *prices),
                *(at, result, error, report),
            ),
        )
    return key


def admin_at(page, org: Org, path: str) -> None:
    """관리자가 화면을 열고 대상 기관을 고른다."""
    page.route(ORGS, lambda r: r.fulfill(json={"items": [org.id]}))
    sign_in(page, "admin", path)
    page.get_by_label("기관 선택").select_option(org.id)


def record(page, pattern) -> list[str]:
    asked = []
    page.on("request", lambda r: asked.append(r.url) if pattern.search(r.url) else None)
    return asked


def refuse(status: int, code: str):
    body = {"code": code, "message": "", "field": None, "requestId": str(uuid4())}
    return lambda route: route.fulfill(status=status, body=json.dumps(body))


def assert_fits(page, viewport: int) -> None:
    width, inner = page.evaluate(
        "[document.documentElement.scrollWidth, window.innerWidth]"
    )
    assert width <= inner
    if viewport < 1000:
        small = page.locator("main").evaluate(
            """main => [...main.querySelectorAll('button, a, input')]
            .filter(e => e.offsetParent && e.getBoundingClientRect().height < 43.5)
            .map(e => e.textContent || e.id)"""
        )
        assert small == []


def expect_state(page, text: str) -> None:
    expect(box(page)).to_contain_text(text, timeout=WORKER)


def confirm_delivery(page, name: str, version: int) -> None:
    """저장본 번호는 요청·응답에서 검증하고 완료 안내에는 노출하지 않는다."""
    pattern = {"보내기": SEND, "다시 보내기": RETRY}.get(name, RECONCILE)
    expect(page.get_by_role("dialog")).not_to_contain_text(f"v{version - 1}")
    with page.expect_response(pattern) as received:
        confirm(page, name)
    response = received.value
    assert response.ok and response.request.post_data_json["version"] == version - 1
    assert response.json()["version"] == version
    expect(result(page)).to_be_visible()
    expect(result(page)).not_to_contain_text(f"v{version}")
    expect(box(page)).not_to_contain_text(response.json()["reportId"])
    expect(box(page)).not_to_contain_text(response.json()["status"])


def confirm_refused(page, name: str, pattern, status: int, code: str) -> None:
    """거절 응답의 코드와 UI에 보이는 안내를 구분한다."""
    with page.expect_response(pattern) as received:
        confirm(page, name)
    response = received.value
    assert (response.status, response.json()["code"]) == (status, code)
    expect(page.locator("main").get_by_role("alert").first).to_be_visible()
    expect(page.locator("main")).not_to_contain_text(code)
