"""D1.1 합성 자료로 격리된 실제 웹·API·워커·PostgreSQL을 함께 검증한다."""

import os
import re
import time
from datetime import timedelta
from uuid import uuid4

from playwright.sync_api import expect

from tests.support.effects import unchanged_database
from tests.support.events import row, to_csv
from tests.support.orgs import PASSWORD, rows
from tests.support.w3 import (
    GENERATIONS,
    action,
    ask,
    body_box,
    chip,
    confirm,
    option,
    progress,
    sign_in,
    sign_out,
)
from tests.support.w4 import press, wait_state


def single(query, *args):
    [(value,)] = rows(query, *args)
    return value


class Visit:
    def __init__(self, page, restart):
        self.page = page
        self.week = "2025-03-17" if restart else "2025-02-17"
        self.month = self.week[:7]
        self.tokens = {}

    def api(self, who, path, data=None, *, method=None, status=200, error=None):
        api = self.page.request
        if who not in self.tokens:
            login = api.post(
                "/api/v1/auth/login",
                data={"email": who + "@example.test", "password": PASSWORD},
            )
            assert login.ok
            self.tokens[who] = login.json()["accessToken"]
        headers = {
            "Authorization": "Bearer " + self.tokens[who],
            "Idempotency-Key": str(uuid4()),
        }
        res = api.fetch(
            "/api/v1/orgs/O1/" + path,
            method=method or ("POST" if data else "GET"),
            data=data,
            headers=headers,
        )
        assert res.status == status, (path, res.status, res.json().get("code"))
        if error:
            assert res.json()["code"] == error
            assert set(res.json()) == {"code", "message", "field", "requestId"}
        return res.json()

    def upload(self, n, fail=False):
        page = self.page
        sign_in(page, "r1", "/imports")
        events = [row(event_time=self.month + "-01 10:00:00")]
        events.extend(
            row(
                "O2" if fail else "O1",
                user_id=f"U{i + 2}",
                event_time=self.month + "-18 10:00:00",
            )
            for i in range(n)
        )
        page.get_by_role("button", name="파일로 직접 넣기").click()
        page.locator("input[type=file]").set_input_files(
            {"name": "events.csv", "mimeType": "text/csv", "buffer": to_csv(events)}
        )
        page.get_by_role("button", name="기간 바꾸기").click()
        page.get_by_label("자료의 첫날").fill(self.month + "-01")
        page.get_by_label("자료의 마지막 날").fill(self.month + "-23")
        with page.expect_response(
            lambda r: r.request.method == "POST" and r.url.endswith("/batches")
        ) as sent:
            page.get_by_role("button", name=re.compile("^자료 넣기")).click()
        assert sent.value.status == 202
        batch = sent.value.json()["id"]
        self.wait("batches/" + batch, "FAILED" if fail else "SUCCEEDED")
        sign_out(page)
        return batch

    def wait(self, path, state):
        end = time.monotonic() + 20
        while True:
            item = self.api("r1", path)
            if item["state"] == state:
                return item
            assert (
                item["state"] in ("QUEUED", "RUNNING", "PROCESSING", "PENDING")
                and time.monotonic() < end
            ), item.get("errorCode")

    def draft(self, batch, label):
        recipient, version, personal = rows(
            "SELECT id::text,version,user_id IS NOT NULL FROM recipients WHERE org_id='O1' AND masked_label=%s",
            label,
        )[0]
        ticket = self.api(
            "r1",
            "generations",
            {
                "kind": "PERSONAL_COACHING" if personal else "ORG_SUMMARY",
                "batchId": batch,
                "weekStart": self.week,
                "courseId": None,
                "recipientId": recipient,
                "recipientVersion": version,
            },
            status=202,
        )
        gen = ticket["id"]
        report = self.wait("generations/" + gen, "SUCCEEDED")["reportId"]
        assert self.api("r1", "reports/" + report)["version"] == 1
        return report, gen

    def change(self, r, cmd, v, who="p1", status=200, **more):
        result = self.api(
            who, f"reports/{r}/{cmd}", dict(version=v, **more), status=status
        )
        assert result["version"] == (1 if cmd == "clone" else v + 1)
        return result

    def forbidden(self, r, version, code):
        with unchanged_database():
            return self.api(
                "p1", f"reports/{r}/send", {"version": version}, status=400, error=code
            )["code"]

    def check_default(self, batch):
        with self.page.expect_request(re.compile("/analytics/weekly[?]")) as req:
            sign_in(self.page, "r1", "/home")
        assert batch in req.value.url
        expect(self.page.get_by_test_id("hero")).to_be_visible()
        sign_out(self.page)


def frozen(r):
    return rows(
        """SELECT approval_hash,body,facts,g.batch_id FROM reports r JOIN generations g
        ON (r.org_id,r.generation_id)=(g.org_id,g.id) WHERE r.org_id='O1' AND r.id=%s""",
        r,
    )[0]


def receipts(r):
    return single(
        """SELECT count(*) FROM receipts x JOIN deliveries d ON x.delivery_id=d.id
        WHERE d.org_id='O1' AND d.report_id=%s""",
        r,
    )


def run_journeys(candidate_sha, *, browser):
    restart = os.environ["RESTART"] == "1"
    matrix = {
        "candidate": candidate_sha,
        "restart": restart,
        "prior": single("SELECT count(*) FROM receipts WHERE channel='SLACK'"),
    }
    ctx = browser.new_context(base_url="http://localhost", locale="ko-KR")
    try:
        page = ctx.new_page()
        page.set_default_timeout(8000)
        visit = Visit(page, restart)
        batch = visit.upload(1)
        edited_slack(visit, batch)
        normal(visit, batch, matrix)
        rejected(visit, batch, matrix)
        uncertain(visit, batch, matrix)
        reload_batch(visit, batch, matrix)
        return matrix
    finally:
        ctx.close()


def normal(v, batch, m):
    page = v.page
    r, g = v.draft(batch, "slack")
    m["report"] = r
    m["foreign"] = []
    for path in ["reports/" + r, "generations/" + g, "recipients", "audit"]:
        with unchanged_database():
            v.api("r2", path, status=404, error="NOT_FOUND")
            m["foreign"].append(404)
    v.forbidden(r, 1, "INVALID_STATE")
    assert v.change(r, "submit", 1, "r1")["status"] == "PENDING"
    v.forbidden(r, 2, "INVALID_STATE")
    sign_in(page, "p1", "/approvals?reportId=" + r)
    version = page.get_by_test_id("version")
    expect(version).to_have_text("2번째 저장본")
    action(page, "승인").click()
    confirm(page, "승인")
    expect(version).to_have_text("3번째 저장본")
    with page.expect_response(re.compile("/send$")) as send:
        press(page, "보내기").click()
        confirm(page, "보내기")
    assert send.value.status == 202 and send.value.json()["version"] == 4
    wait_state(r, "ACCEPTED")
    expect(version).to_have_text("5번째 저장본", timeout=20000)
    status, db_version = rows(
        "SELECT status,version FROM reports WHERE org_id='O1' AND id=%s", r
    )[0]
    m["versions"] = (
        int(version.inner_text().removesuffix("번째 저장본")),
        v.api("p1", "reports/" + r)["version"],
        db_version,
    )
    m["sent"] = (status, db_version, receipts(r))
    assert m["sent"] == ("SENT", 5, 1)
    assert (
        single(
            "SELECT count(*) FROM receipts WHERE digest=%s AND channel='SLACK'",
            frozen(r)[0],
        )
        == 1
    )
    sign_out(page)
    with page.expect_response(re.compile("/audit[?]")) as history:
        sign_in(page, "r1", "/reports/history")
    assert history.value.ok
    expect(page.locator("main")).to_contain_text("보내기를 눌렀어요")
    sign_out(page)
    m["traced"] = trace(v, r, g, 5)


def trace(v, r, g, last):
    today = single(
        "SELECT (created_at AT TIME ZONE 'UTC')::date FROM generations WHERE org_id='O1' AND id=%s",
        g,
    )
    period = f"from={today - timedelta(days=1)}T00:00:00Z&until={today + timedelta(days=2)}T00:00:00Z"
    calls = v.api("admin", f"llm-calls?{period}&generationId={g}")["items"]
    logs = v.api("admin", f"audit?{period}&reportId={r}")["items"]
    assert sorted(x["version"] for x in logs) == list(range(1, last + 1))
    assert len(calls) == 1 and calls[0]["costUsd"] is not None
    return sum(
        x["requestId"] == calls[0]["requestId"] and x["reportId"] == r for x in logs
    )


def rejected(v, batch, m):
    r, _ = v.draft(batch, "personal")
    v.change(r, "submit", 1, "r1")
    v.change(r, "reject", 2, reason="내용 보완")
    m["denied"] = [v.forbidden(r, 3, "INVALID_STATE")]
    clone = v.change(r, "clone", 3, "r1", 201)["reportId"]
    v.change(clone, "submit", 1, "r1")
    v.change(clone, "approve", 2)
    rows(
        "UPDATE recipients SET revoked_at=now() WHERE org_id='O1' AND masked_label='personal' RETURNING version"
    )
    m["denied"].append(v.forbidden(clone, 3, "RECIPIENT_UNAVAILABLE"))
    assert receipts(r) == receipts(clone) == 0
    rows(
        "UPDATE recipients SET revoked_at=NULL,version=version+1 WHERE org_id='O1' AND masked_label='personal' RETURNING version"
    )


def uncertain(v, batch, m):
    r, _ = v.draft(batch, "group")
    v.change(r, "submit", 1, "r1")
    edited = v.api(
        "p1",
        "reports/" + r,
        {"version": 2, "body": "편집 후 승인할 합성 본문"},
        method="PATCH",
    )
    assert edited["version"] == 3
    v.change(r, "approve", 3)
    d = v.change(r, "send", 4, status=202)["deliveryId"]
    wait_state(r, "UNKNOWN")
    assert receipts(r) == 1
    with unchanged_database():
        v.api(
            "p1",
            f"deliveries/{d}/retry",
            {"version": 6},
            status=400,
            error="INVALID_STATE",
        )
    done = v.api(
        "admin",
        f"deliveries/{d}/reconcile",
        {"version": 6, "outcome": "ACCEPTED", "evidenceRef": "local-" + d},
    )
    m["reconciled"] = (done["status"], receipts(r))


def reload_batch(v, batch, m):
    r = m["report"]
    m["before"] = frozen(r)
    assert m["before"][0] and str(m["before"][3]) == batch
    new = v.upload(2)

    def weekly(b):
        return v.api("r1", f"analytics/weekly?batchId={b}&weekStart={v.week}")

    assert weekly(batch)["metrics"]["active"] == 1
    assert weekly(new)["metrics"]["active"] == 2
    v.upload(1, fail=True)
    v.check_default(new)
    m["after"] = frozen(r)


def edited_slack(v, batch):
    page = v.page
    with page.expect_request(re.compile("/analytics/weekly[?]")) as req:
        sign_in(page, "r1", "/home")
    assert batch in req.value.url
    expect(page.get_by_test_id("hero")).to_be_visible()
    page.get_by_role("navigation", name="주 메뉴").get_by_role(
        "link", name=re.compile("보고서")
    ).click()
    chip(page, "강의", "K1").click()
    option(page, "slack").click()
    with page.expect_response(GENERATIONS) as created:
        ask(page).click()
    assert created.value.status == 202
    g = created.value.json()["id"]
    expect(progress(page)).to_contain_text("초안을 만들었어요", timeout=20000)
    progress(page).get_by_role("link").click()
    r = v.api("r1", "generations/" + g)["reportId"]
    assert str(frozen(r)[3]) == batch
    action(page, "승인 요청").click()
    confirm(page, "승인 요청")
    version = page.get_by_test_id("version")
    expect(version).to_have_text("2번째 저장본")
    sign_out(page)
    sign_in(page, "p1", "/approvals?reportId=" + r)
    body_box(page).fill("승인자가 다듬은 문안이에요.")
    page.get_by_role("button", name="저장", exact=True).click()
    expect(version).to_have_text("3번째 저장본")
    action(page, "승인").click()
    confirm(page, "승인")
    expect(version).to_have_text("4번째 저장본")
    press(page, "보내기").click()
    confirm(page, "보내기")
    expect(version).to_have_text("6번째 저장본", timeout=20000)
    assert v.api("p1", "reports/" + r)["status"] == "SENT"
    assert receipts(r) == 1 and trace(v, r, g, 6) == 1
    sign_out(page)
