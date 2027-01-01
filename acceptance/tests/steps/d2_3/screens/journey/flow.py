"""빈 볼륨에서 새 시드 두 벌을 화면으로 올리고 이력까지 잇는 여정(D2.3 §1 자동 여정).

첫 기동에서 한 번 진행해 본 것을 적어 두고, 재시작한 뒤에는 적어 둔 것과 지금을 비교한다.
"""

import json
import re
import subprocess
import sys
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
from playwright.sync_api import expect

from tests.e2e.journeys import Visit, frozen, receipts, single, trace
from tests.steps.d2_3.files import CONTEXT
from tests.support.effects import OWNER_DB, unchanged_database
from tests.support.orgs import rows
from tests.support.w3 import (
    GENERATIONS,
    action,
    ask,
    body_box,
    chip,
    confirm,
    heading,
    option,
    preview,
    progress,
    sign_in,
    sign_out,
)
from tests.support.w4 import admin_at, box, press, wait_state

NOTES = Path("/out/d2_3.json")
SIM = Path("/app/tools/sim")
START, UNTIL, WEEK = "2026-11-02", "2026-12-28", "2026-12-21"
O1 = SimpleNamespace(id="O1")
LOAD = 60_000
KEPT = {
    "batches": "id::text, state, source, file_hash",
    "reports": "id::text, kind, status, version, approval_hash, body",
    "deliveries": "id::text, state",
    "report_audit_logs": "count(*)",
    "llm_call_logs": "count(*)",
}


def kept():
    """재시작 뒤에도 그대로여야 하는 것."""
    found = {}
    for table, columns in KEPT.items():
        query = f"SELECT {columns} FROM {table} WHERE org_id='O1'"  # noqa: S608
        order = "" if "count" in columns else " ORDER BY 1"
        found[table] = [list(r) for r in rows(query + order)]
    query = """SELECT x.delivery_id::text, x.channel, x.digest FROM receipts x
        JOIN deliveries d ON d.id=x.delivery_id WHERE d.org_id='O1' ORDER BY 1"""
    found["receipts"] = [list(r) for r in rows(query)]
    return found


def generate(base: Path) -> dict[str, Path]:
    made = {}
    for kind, name in (("normal", "demo_normal"), ("problem", "demo")):
        out = base / "seed" / kind
        command = [
            sys.executable,
            SIM / "generate.py",
            "--config",
            SIM / f"{name}.json",
        ]
        places = ["--out", out, "--truth", base / "truth" / kind]
        subprocess.run([*command, *places], check=True)
        made[kind] = out
    return made


def week_name(today: date) -> str:
    """홈의 규칙을 따로 계산한다. 주의 마지막 날이 7일보다 오래됐으면 기간으로 부른다."""
    recent = today <= date.fromisoformat(WEEK) + timedelta(days=13)
    return "이번 주에" if recent else "12월 21일 ~ 27일 주간에"


def today() -> date:
    return datetime.now(timezone(timedelta(hours=9))).date()


class Story:
    def __init__(self, page, folder: Path):
        self.page, self.visit = page, Visit(page, False)
        self.visit.week = WEEK
        self.seen: dict = {}
        self.folder = folder
        self.seeds = generate(folder)

    def shot(self, name):
        self.page.screenshot(path=f"/out/d2_3-{name}.png", full_page=True)

    def load(self, kind) -> str:
        """적재 화면에서 학습 기록과 차시 자료를 고른다. courses.json만 다른 폴더에 있다."""
        page, base = self.page, self.seeds[kind]
        sign_in(page, "r1", "/settings/imports")
        page.get_by_role("button", name="파일로 직접 넣기").click()
        page.locator("input[type=file]").set_input_files(base / "O1/events.csv")
        page.get_by_role("button", name="기간 바꾸기").click()
        page.get_by_label("자료의 첫날").fill(START)
        page.get_by_label("자료의 마지막 날").fill(
            (date.fromisoformat(UNTIL) - timedelta(days=1)).isoformat()
        )
        page.get_by_role("button", name=re.compile("^더 넣을 자료가 있어요")).click()
        picker = page.locator("input[type=file][multiple]")
        picker.set_input_files(base / "courses.json")
        picker.set_input_files([base / "O1" / name for name in CONTEXT[1:]])
        page.get_by_role("button", name="연습용 가상 자료", exact=True).click()
        with page.expect_response(
            lambda r: r.request.method == "POST" and r.url.endswith("/batches")
        ) as sent:
            page.get_by_role("button", name=re.compile("^자료 넣기")).click()
        assert sent.value.status == 202
        batch = sent.value.json()["id"]
        card = page.get_by_role("listitem").filter(
            has=page.locator(f'[data-batch="{batch}"]')
        )
        expect(card).to_contain_text("사용할 수 있음", timeout=LOAD)
        expect(card).not_to_contain_text(batch[:8])
        self.shot(f"load-{kind}")
        return batch

    def home(self, kind) -> str:
        """홈을 읽기만 한다. 쓰기는 없다."""
        page = self.page
        # 배경 분류가 질문의 이름표를 다 쓴 뒤에 잰다.
        self.classified()
        with unchanged_database():
            page.get_by_role("navigation", name="주 메뉴").get_by_role(
                "link", name=re.compile("^홈")
            ).click()
            first = page.locator("main").get_by_test_id("first")
            expect(first).to_be_visible()
            expect(page.locator("main").get_by_test_id("source")).to_contain_text(
                "연습용 가상 자료"
            )
            self.seen[f"home_{kind}"] = first.inner_text()
            self.seen[f"main_{kind}"] = page.locator("main").inner_text()
        self.shot(f"home-{kind}")
        return first.inner_text()

    def classified(self):
        query = """SELECT count(*) FROM questions q WHERE NOT EXISTS (SELECT 1
            FROM question_labels l WHERE l.org_id=q.org_id AND l.batch_id=q.batch_id
            AND l.question_id=q.question_id)"""
        for _ in range(300):
            if single(query) == 0:
                return
            self.page.wait_for_timeout(200)
        raise AssertionError("질문 분류가 끝나지 않았다")

    def lessons(self, batch) -> dict:
        """강의마다 선별된 차시의 분자·분모."""
        found = {}
        for course in ("JAVA", "SQL", "PYTHON", "WEB"):
            path = (
                f"analytics/lessons?batchId={batch}&weekStart={WEEK}&courseId={course}"
            )
            items = self.visit.api("r1", path)["items"]
            found[course] = [
                [
                    x["position"],
                    x["notAdvanced"]["numerator"],
                    x["notAdvanced"]["denominator"],
                ]
                for x in items
                if x["judgment"]
            ]
        return found

    def course(self):
        page = self.page
        page.get_by_role("link", name="이 차시 보기").click()
        expect(heading(page)).to_have_text("Java 객체지향 기초")
        line = page.get_by_role("row").filter(has_text="생성자와 객체 생성")
        expect(line).to_contain_text("먼저 확인할 차시")
        expect(line).to_contain_text("109명 중 42명")
        self.shot("course")

    def request(self) -> tuple[str, str]:
        """화면의 요청 버튼을 누르고 (리포트, 생성) ID를 돌려준다."""
        page = self.page
        with page.expect_response(GENERATIONS) as sent:
            ask(page).click()
        assert sent.value.status == 202, sent.value.text()
        made = sent.value.json()["id"]
        expect(progress(page)).to_contain_text("초안을 만들었어요", timeout=20_000)
        report = self.visit.wait("generations/" + made, "SUCCEEDED")["reportId"]
        progress(page).get_by_role("link").click()
        expect(preview(page)).to_be_visible()
        return report, made

    @contextmanager
    def saved(self, method):
        """리포트를 바꾸는 요청이 성공으로 끝나기를 기다린다."""
        with self.page.expect_response(
            lambda r: r.request.method == method and "/reports/" in r.url
        ) as answer:
            yield answer
        assert answer.value.ok, answer.value.text()

    def edit(self, text):
        page = self.page
        body_box(page).fill(body_box(page).input_value() + text)
        with self.saved("PATCH"):
            page.get_by_role("button", name="저장", exact=True).click()
        expect(preview(page)).to_contain_text(text.strip())

    def do(self, name, status, reason=None):
        """할 수 있는 일을 누르고 상태가 바뀌는지 본다."""
        page = self.page
        action(page, name).click()
        if reason:
            page.get_by_role("textbox", name=re.compile("고쳐야 할 점")).fill(reason)
            page.get_by_role("button", name="수정 요청 보내기").click()
        with self.saved("POST") as response:
            confirm(page, name)
        assert response.value.json()["status"] == status
        label = {"PENDING": "승인 대기", "REJECTED": "수정 요청", "APPROVED": "승인됨"}
        expect(page.locator("[aria-current=step]")).to_contain_text(label[status])
        expect(page.locator("main")).not_to_contain_text(status)

    def improvement(self):
        """고쳐 제출 → 반려 → 복제 → 다시 제출 → 승인. 모델은 부르지 않는다."""
        page, seen = self.page, self.seen
        calls = "SELECT count(*) FROM llm_call_logs WHERE org_id='O1'"
        before = single(calls)
        page.get_by_role("link", name="강의 개선 보고서 만들기").click()
        option(page, "slack").click()
        report, _ = self.request()
        seen["improvement_calls"] = single(calls) - before
        self.edit("\n\n예제를 하나 더 보여 줍니다.")
        seen["refused"] = [self.refused(report)]
        self.do("승인 요청", "PENDING")
        seen["refused"].append(self.refused(report))
        self.turn("p1", f"/reports?reportId={report}")
        expect(page.get_by_role("region", name="확인한 차시")).to_be_visible()
        self.do("수정 요청", "REJECTED", "예제를 바꿔 주세요")
        seen["refused"].append(self.refused(report))
        self.turn("r1", f"/reports?reportId={report}")
        with self.saved("POST"):
            action(page, "고쳐서 다시 쓰기").click()
        query = "SELECT id::text FROM reports WHERE org_id='O1' AND parent_id=%s"
        expect(page).not_to_have_url(re.compile(report))
        clone = single(query, report)
        expect(preview(page)).to_contain_text("예제를 하나 더 보여 줍니다.")
        self.do("승인 요청", "PENDING")
        self.turn("p1", f"/reports?reportId={clone}")
        self.do("승인", "APPROVED")
        self.shot("improvement-approved")
        seen["improvement"] = [report, clone]

    def refused(self, report) -> list:
        """승인본이 아니면 보낼 수 없다. 발송 행과 접수도 생기지 않는다."""
        version = self.visit.api("p1", "reports/" + report)["version"]
        code = self.visit.forbidden(report, version, "INVALID_STATE")
        sent = "SELECT count(*) FROM deliveries WHERE org_id='O1' AND report_id=%s"
        return [code, single(sent, report), receipts(report)]

    def turn(self, name, path):
        sign_out(self.page)
        sign_in(self.page, name, path)

    def summary(self):
        """승인자가 고쳐 승인하고 Slack으로 보낸다."""
        page, seen = self.page, self.seen
        self.turn("r1", "/reports")
        chip(page, "보고서 종류", "기관 주간 보고").click()
        option(page, "slack").click()
        report, made = self.request()
        self.do("승인 요청", "PENDING")
        self.turn("p1", f"/reports?reportId={report}")
        self.edit("\n\n검토를 마쳤습니다.")
        self.do("승인", "APPROVED")
        press(page, "보내기").click()
        confirm(page, "보내기")
        wait_state(report, "ACCEPTED")
        expect(box(page)).to_contain_text("보냈어요", timeout=20_000)
        self.shot("summary-sent")
        digest = "SELECT x.digest FROM receipts x JOIN deliveries d ON d.id=x.delivery_id WHERE d.report_id=%s"
        seen["summary"] = {
            "status": self.visit.api("p1", "reports/" + report)["status"],
            "receipts": receipts(report),
            "same_digest": single(digest, report) == frozen(report)[0],
        }
        seen["summary_ids"] = [report, made]

    def reachable(self, users):
        """합성 학습자에게는 수신처가 없다. 여정에서 유일하게 DB에 직접 넣는 값이다."""
        with psycopg.connect(OWNER_DB) as db, db.cursor() as cur:
            cur.executemany(
                "INSERT INTO recipients VALUES ('O1',%s,%s,'EMAIL',%s,%s,1,true,now(),NULL)",
                [(str(uuid4()), u, f"{u} 메일", f"mock/{u}") for u in users],
            )

    def learners(self, batch):
        """안내 대상을 정답 파일과 대조한다. 정답은 이 시험만 읽는다."""
        path = f"support?batchId={batch}&weekStart={WEEK}&limit=100"
        found, cursor = [], None
        while True:
            more = f"&cursor={cursor}" if cursor else ""
            answer = self.visit.api("r1", path + more)
            found += answer["items"]
            if (cursor := answer["nextCursor"]) is None:
                break
        truth = json.loads((self.folder / "truth/problem/truth.json").read_text())
        kinds = {(x["user"], x["course"]): x["kind"] for x in truth["enrollments"]}
        available = [x for x in found if x["available"]]
        tally: dict[str, int] = {}
        for item in available:
            kind = kinds[item["userId"], item["courseId"]]
            tally[kind] = tally.get(kind, 0) + 1
        self.seen["available"] = tally
        over = {
            (x["user"], x["course"])
            for x in truth["enrollments"]
            if x["reason"]["completed_on"] or x["reason"]["ended_on"]
        }
        offered = {(x["userId"], x["courseId"]) for x in available}
        self.seen["over"] = [len(over), len(over & offered)]
        self.seen["compared"] = [len(found), len(kinds)]

    def notice(self):
        """안내문은 이메일이다. 대역이 시간 초과를 내므로 결과를 모르고, 관리자가 대사한다."""
        page, seen = self.page, self.seen
        self.turn("r1", "/learners")
        expect(page.get_by_role("region", name="학습자 목록")).to_be_visible()
        picked = page.get_by_role("checkbox", name=re.compile("선택$")).first
        picked.click()
        self.shot("learners")
        with page.expect_response(GENERATIONS) as sent:
            page.get_by_role("button", name=re.compile("초안 만들기")).click()
        assert sent.value.status == 202
        made = sent.value.json()["id"]
        report = self.visit.wait("generations/" + made, "SUCCEEDED")["reportId"]
        self.visit.change(report, "submit", 1, "r1")
        self.turn("p1", f"/reports?reportId={report}")
        self.do("승인", "APPROVED")
        press(page, "보내기").click()
        confirm(page, "보내기")
        wait_state(report, "UNKNOWN")
        seen["notice_receipts"] = receipts(report)
        sign_out(page)
        admin_at(page, O1, "/reports/history")
        page.get_by_role("link", name="확인하러 가기").click()
        press(page, "도착했어요").click()
        box(page).get_by_role("textbox", name=re.compile("확인 번호")).fill("local-1")
        press(page, "결과 기록하기").click()
        confirm(page, "도착 확인")
        wait_state(report, "ACCEPTED")
        seen["notice"] = [report, made]
        seen["notice_status"] = self.visit.api("p1", "reports/" + report)["status"]
        seen["notice_after"] = receipts(report)
        sign_out(page)

    def history(self):
        """세 역할이 이력에서 볼 수 있는 것과 요청 ID의 연결."""
        page, seen = self.page, self.seen
        report, made = seen["summary_ids"]
        seen["history"] = {}
        for who in ("r1", "p1"):
            with page.expect_response(re.compile("/audit[?]")) as asked:
                sign_in(page, who, "/reports/history")
            expect(page.locator("main")).to_contain_text("보내기를 눌렀어요")
            seen["history"][who] = asked.value.status
            self.shot(f"history-{who}")
            sign_out(page)
        with page.expect_response(re.compile("/audit[?]")) as asked:
            admin_at(page, O1, "/reports/history")
        seen["history"]["admin"] = asked.value.status
        self.shot("history-admin")
        sign_out(page)
        period = "from=2026-01-01T00:00:00Z&until=2036-01-01T00:00:00Z"
        for who in ("r1", "p1"):
            self.visit.api(who, f"llm-calls?{period}", status=403, error="FORBIDDEN")
        version = self.visit.api("p1", "reports/" + report)["version"]
        seen["traced"] = trace(self.visit, report, made, version)

    def run(self) -> dict:
        seen = self.seen
        seen["today"] = today().isoformat()
        normal = self.load("normal")
        self.home("normal")
        seen["lessons_normal"] = self.lessons(normal)
        sign_out(self.page)
        problem = self.load("problem")
        self.home("problem")
        seen["lessons_problem"] = self.lessons(problem)
        seen["lessons_normal_again"] = self.lessons(normal)
        self.course()
        self.improvement()
        self.summary()
        users = [
            u
            for (u,) in rows(
                "SELECT DISTINCT user_id FROM enrollments WHERE org_id='O1' AND batch_id=%s",
                problem,
            )
        ]
        self.reachable(users)
        self.learners(problem)
        self.notice()
        self.history()
        seen["batches"] = [normal, problem]
        return seen
