"""README 시연. 웹 주소로 적재부터 발송과 발송 차단까지 차례로 요청한다.

tests/e2e/compose.yaml의 로컬 수신 대역과 함께 쓴다. 외부로 보내지 않는다.
"""

from pathlib import Path
import sys
import time
from uuid import uuid4

import httpx

from tests.support.effects import unchanged_database
from tests.support.events import upload_form

WEEK = "2025-02-17"
# 발송 접수가 끝나기 전의 리포트는 APPROVED로 남아 있다.
WAITING = {"QUEUED", "RUNNING", "APPROVED"}


class Demo:
    def __init__(self, web):
        self.web = web
        self.tokens = {}

    def login(self, who):
        if who not in self.tokens:
            login = self.web.post(
                "/api/v1/auth/login",
                json={"email": f"{who}@example.test", "password": "local-demo"},
            )
            login.raise_for_status()
            self.tokens[who] = login.json()["accessToken"]

    def call(self, who, path, *, status=200, **body):
        self.login(who)
        result = self.web.request(
            "POST" if body else "GET",
            "/api/v1/orgs/O1/" + path,
            headers={
                "Authorization": "Bearer " + self.tokens[who],
                "Idempotency-Key": str(uuid4()),
            },
            **body,
        )
        if result.status_code != status:
            raise SystemExit(f"실패: {path.split('/')[0]} {result.status_code}")
        return result.json()

    def wait(self, path, field="state", done="SUCCEEDED"):
        end = time.monotonic() + 60
        while True:
            item = self.call("r1", path)
            if item[field] == done:
                return item
            if item[field] not in WAITING or time.monotonic() > end:
                raise SystemExit(f"실패: {path.split('/')[0]} {item[field]}")
            time.sleep(0.5)

    def draft(self, batch, recipient):
        ticket = self.call(
            "r1",
            "generations",
            status=202,
            json={
                "kind": "ORG_SUMMARY",
                "batchId": batch,
                "weekStart": WEEK,
                "courseId": None,
                "recipientId": recipient["id"],
                "recipientVersion": recipient["version"],
            },
        )
        report = self.wait("generations/" + ticket["id"])["reportId"]
        return report, self.call("r1", "reports/" + report)

    def change(self, who, report, command, version, **more):
        self.call(who, f"reports/{report}/{command}", json={"version": version, **more})
        item = self.call("r1", "reports/" + report)
        return f"{item['status']} v{item['version']}"

    def blocked(self, report, version):
        """거절된 발송은 업무 자료·감사·발송 원장·수신 원장을 하나도 바꾸지 않는다."""
        self.login("p1")
        with unchanged_database():
            body = self.call(
                "p1", f"reports/{report}/send", status=400, json={"version": version}
            )
        return "400 " + body["code"]


def scenes(web, content):
    demo = Demo(web)
    batch = demo.call(
        "r1", "batches", status=202, **upload_form(content, until="2025-02-24")
    )["id"]
    yield "적재", demo.wait("batches/" + batch)["state"]
    weekly = demo.call("r1", f"analytics/weekly?batchId={batch}&weekStart={WEEK}")
    yield "대시보드", f"활동 학습자 {weekly['metrics']['active']}명"
    known = {r["maskedLabel"]: r for r in demo.call("r1", "recipients")["items"]}
    report, item = demo.draft(batch, known["slack"])
    yield "초안", f"{item['status']} v{item['version']}"
    yield "미승인 발송", demo.blocked(report, 1)
    yield "제출", demo.change("r1", report, "submit", 1)
    yield "결재 전 발송", demo.blocked(report, 2)
    yield "승인", demo.change("p1", report, "approve", 2)
    demo.call("p1", f"reports/{report}/send", status=202, json={"version": 3})
    sent = demo.wait("reports/" + report, "status", "SENT")
    yield "발송", f"{sent['status']} v{sent['version']}"
    other, _ = demo.draft(batch, known["group"])
    demo.change("r1", other, "submit", 1)
    yield "반려", demo.change("p1", other, "reject", 2, reason="내용 보완")
    yield "반려본 발송", demo.blocked(other, 3)


if __name__ == "__main__":
    with httpx.Client(base_url="http://web", timeout=20) as client:
        for name, result in scenes(client, Path(sys.argv[1]).read_bytes()):
            print(f"{name}: {result}", flush=True)
