"""T1·T2 새 시드 여정과 재시작. 첫 기동에서 진행하고 재시작 뒤에는 남은 자료를 다시 본다."""

import json
import os
from datetime import date

import pytest
from playwright.sync_api import expect
from tests.steps.d2_3.screens.journey.flow import NOTES, Story, kept, week_name
from tests.support.w3 import preview, sign_in, sign_out
from tests.support.w4 import box

NONE = {"JAVA": [], "SQL": [], "PYTHON": [], "WEB": []}


@pytest.fixture(scope="module")
def seen(browser, tmp_path_factory):
    if os.environ["RESTART"] == "1":
        return json.loads(NOTES.read_text(encoding="utf-8"))
    ctx = browser.new_context(
        base_url="http://localhost",
        locale="ko-KR",
        viewport={"width": 1440, "height": 900},
        reduced_motion="reduce",
    )
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    try:
        found = Story(page, tmp_path_factory.mktemp("story")).run()
    except BaseException:
        page.screenshot(path="/out/d2_3-failed.png", full_page=True)
        raise
    finally:
        ctx.close()
    found |= {"errors": errors, "kept": kept()}
    NOTES.write_text(json.dumps(found, ensure_ascii=False, default=str), "utf-8")
    return json.loads(NOTES.read_text(encoding="utf-8"))


def test_t2_quiet_seed_names_no_course(seen):
    assert seen["lessons_normal"] == NONE
    said = week_name(date.fromisoformat(seen["today"]))
    assert f"{said} 따로 확인할 차시는 없어요" in seen["home_normal"]
    assert "문제 없" not in seen["main_normal"]


def test_t1_problem_seed_leads_to_java(seen):
    assert "Java 객체지향 기초 3차시 · 외 1개 차시" in seen["home_problem"]
    assert seen["lessons_problem"] == NONE | {
        "JAVA": [[3, 42, 109]],
        "PYTHON": [[2, 46, 122]],
    }
    # 앞 배치의 결과는 새 배치 뒤에도 같다.
    assert seen["lessons_normal_again"] == seen["lessons_normal"]


def test_t1_only_approved_reports_are_sent(seen):
    assert seen["improvement_calls"] == 0
    assert seen["refused"] == [["INVALID_STATE", 0, 0]] * 3
    assert seen["summary"] == {"status": "SENT", "receipts": 1, "same_digest": True}


def test_t1_unknown_mail_is_reconciled_without_sending_again(seen):
    assert (seen["notice_receipts"], seen["notice_after"]) == (1, 1)
    assert seen["notice_status"] == "SENT"


def test_t1_history_follows_the_roles(seen):
    assert seen["history"] == {"r1": 200, "p1": 200, "admin": 200}
    assert seen["traced"] == 1
    assert seen["errors"] == []


def test_t2_closed_learners_are_never_offered(seen):
    """수료·휴강·종료·복귀·최근 학습 수강은 안내할 수 없다. 정답 파일의 유형으로 센다."""
    count, enrolled = seen["compared"]
    assert count == enrolled > 0
    assert seen["available"]
    finished, offered = seen["over"]
    assert finished > 0 and offered == 0
    assert set(seen["available"]) <= {"SELECTIVE_STOP", "EARLY_STOP", "LONG_ABSENCE"}


def test_t1_restart_keeps_everything(seen, page):
    """다시 올리지 않아도 배치·문서·접수·승인 지문이 같고, 화면이 그대로 열린다."""
    assert kept() == seen["kept"]
    assert len(seen["kept"]["receipts"]) == 2
    report, _ = seen["summary_ids"]
    sign_in(page, "r1", "/home")
    expect(page.get_by_test_id("first")).to_contain_text("Java 객체지향 기초 3차시")
    sign_out(page)
    sign_in(page, "r1", f"/reports?reportId={report}")
    expect(preview(page)).to_contain_text("검토를 마쳤습니다.")
    expect(box(page)).to_contain_text("보냈어요")
    assert kept() == seen["kept"]
