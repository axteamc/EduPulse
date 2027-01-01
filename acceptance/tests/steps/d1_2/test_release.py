"""호스트 실행기(tools/release_runner.py)가 남긴 설치·시연·복귀 관측을 판정한다."""

import json
import os
from pathlib import Path

import pytest

SEED = {
    "organizations": 2,
    "accounts": 6,
    "course_assignments": 2,
    "recipients": 6,
    "batches": 2,
    "import_rows": 4,
    "events": 4,
}


@pytest.fixture(scope="module")
def seen():
    data = json.loads(Path("/out/observations.json").read_text(encoding="utf-8"))
    assert data["run"] == os.environ["DRILL_ID"]
    return data["stages"]


def counts(stage):
    return {name: n for name, (n, _) in stage["tables"].items() if n}


def test_t1_install(seen):
    for name in ("install", "reinstall"):
        assert seen[name]["login"] == 200
        assert seen[name]["running"] == ["api", "db", "web", "worker"]
        assert counts(seen[name]) == SEED
    assert seen["clean"] == {"env": False, "images": 0, "volumes": 0}
    assert seen["install"]["volume"] != seen["reinstall"]["volume"]


def test_t1_restart(seen):
    before, after = seen["demo"], seen["restart"]
    assert after["login"] == 200
    assert after["tables"] == before["tables"]
    assert after["volume"] == before["volume"]
    assert after["started"] != before["started"]


def test_g1_readme_demo(seen):
    assert seen["demo"]["scenes"] == [
        "적재: SUCCEEDED",
        "대시보드: 활동 학습자 6명",
        "초안: DRAFT v1",
        "미승인 발송: 400 INVALID_STATE",
        "제출: PENDING v2",
        "결재 전 발송: 400 INVALID_STATE",
        "승인: APPROVED v3",
        "발송: SENT v5",
        "반려: REJECTED v3",
        "반려본 발송: 400 INVALID_STATE",
    ]
    assert seen["demo"]["sample_copied"] is True


def test_g1_readme_seed(seen):
    """D2.3 새 시드 시연 절. 올릴 파일만 꺼내고 정답은 꺼내지 않는다."""
    names = {
        *("courses.json", "manifest.json", "O1/assignments.csv", "O1/enrollments.csv"),
        *("O1/event_lessons.csv", "O1/events.csv", "O1/questions.csv"),
        "O1/quiz_results.csv",
    }
    assert seen["seed"] == {
        "files": sorted(f"{kind}/{n}" for kind in ("normal", "problem") for n in names),
        "events": {"normal": 23_070, "problem": 22_307},
        "tables_unchanged": True,
    }


def test_g1_receipts(seen):
    ledger = seen["demo"]["ledger"]
    assert ledger["reports"] == [["REJECTED", 3], ["SENT", 5]]
    assert ledger["deliveries"] == [["SENT", "ACCEPTED"]]
    assert ledger["receipts"] == [["SLACK", 1]]


@pytest.mark.parametrize("case", ["missing", "password"])
def test_g2_bad_setting(seen, case):
    base, bad = seen["baseline"], seen[case]
    assert bad["login"] == {"missing": 502, "password": 500}[case]
    assert bad["smoke"] == 1
    assert bad["state"]["tables"] == base["state"]["tables"]
    assert bad["applied"]["api"] != base["applied"]["api"]
    if case == "missing":
        assert bad["up"] != 0
        assert bad["status"] == {"api": "exited", "worker": "exited"}
    else:
        # 상태 검사는 통과하므로 로그인 점검 없이는 실패를 알 수 없다.
        assert bad["up"] == 0
        assert bad["status"]["api"] == "running"
        assert bad["leaked"] is False


@pytest.mark.parametrize("case", ["missing", "password"])
def test_g2_rollback(seen, case):
    base, back = seen["baseline"], seen[case + "_rollback"]
    assert base["login"] == base["report"] == 200
    assert base["smoke"] == base["up"] == 0
    assert set(base["applied"]) == {"api", "db", "web", "worker"}
    assert back == base
