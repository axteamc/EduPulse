"""check.py 자체의 회귀 시험. 호스트에서 python -m pytest tools/test_check.py 로 실행한다."""

import ast
import xml.etree.ElementTree as ET

import check
import pytest


def test_role_from_step_and_branch():
    assert check.role_of("A1.1", "") == "A"
    assert check.role_of("all", "codex/b2.1-approval") == "B"
    assert check.role_of("all", "codex/cq2") == "C"
    assert check.role_of("D0.3", "codex/a1.1") is None
    assert check.role_of("all", "docs/spec") is None


def test_owner_of_paths_and_modules():
    assert check.owner_of("tests/steps/a1_1/test_x.py") == "A"
    assert check.owner_of("tests.steps.c1_2.test_worker") == "C"
    assert check.owner_of("modules.reports.test_api") == "B"
    assert check.owner_of("server/modules/delivery/queue.py") == "C"
    assert check.owner_of("test_d0") == "D"
    assert check.owner_of("server/core.py") == "D"


def test_junior_cannot_touch_shared_paths():
    rows = [
        ("M", "server/modules/ingest/api.py"),
        ("A", "tests/steps/a1_1/test_ingest.py"),
        ("M", "개발산출물/09_진행_현황.md"),
        ("M", "tools/check.py"),
        ("M", ".github/workflows/ci.yml"),
        ("A", "server/modules/reports/x.py"),
    ]
    bad = check.check_owner(rows, "A")
    assert [b.split(": ")[1].split(" ")[0] for b in bad] == [
        "tools/check.py",
        ".github/workflows/ci.yml",
        "server/modules/reports/x.py",
    ]
    assert check.check_owner(rows, None) == []


def test_existing_schema_is_append_only():
    rows = [
        ("M", "contracts/schema.sql"),
        ("D", "migrations/001_init.sql"),
        ("A", "migrations/002_add.sql"),
        ("M", "server/db/seed.sql"),
    ]
    found = check.check_protected(rows)
    assert len(found) == 2
    assert "contracts/schema.sql" in found[0]
    assert "migrations/001_init.sql" in found[1]


@pytest.mark.parametrize(
    "source, vacuous",
    [
        ("assert True", True),
        ("assert 1 == 1", True),
        ("assert x == x", True),
        ("assert x or True", True),
        ("assert x == 1", False),
        ("assert f(x) <= 3", False),
    ],
)
def test_vacuous_assertions(source, vacuous):
    assert check.vacuous(ast.parse(source).body[0].test) is vacuous


def test_tests_without_assertions_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "APP", tmp_path)
    (tmp_path / "test_x.py").write_text(
        "def helper(r):\n    assert r == 1\n"
        "def test_t1_uses_helper():\n    helper(1)\n"
        "def test_t2_no_check():\n    print(1)\n"
        "def test_t3_constant():\n    assert True\n",
        encoding="utf8",
    )
    problems, names = check.check_tests([tmp_path / "test_x.py"])
    assert names == {"test_t1_uses_helper", "test_t2_no_check", "test_t3_constant"}
    assert any("단언 없는 시험" in p and "test_t2_no_check" in p for p in problems)
    assert any("항상 참인 단언" in p for p in problems)
    assert not any("test_t1_uses_helper" in p for p in problems)


def test_required_labels():
    names = {"test_t1_a", "test_t2_b", "test_g1_c", "test_helper"}
    assert check.missing_labels("A1.1", names) == ["G2", "G3", "T3"]
    assert check.missing_labels("AQ1", {"test_g1_a", "test_g2_b", "test_g3_c"}) == []


def test_db_env_must_be_isolated(monkeypatch):
    for var in check.DB_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db/edupulse_d0")
    assert check.check_db_env() == []
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@prod.example.com/edupulse")
    assert len(check.check_db_env()) == 1


def junit(cases):
    root = ET.Element("testsuites")
    suite = ET.SubElement(root, "testsuite")
    for classname, name, outcome in cases:
        case = ET.SubElement(suite, "testcase", classname=classname, name=name)
        if outcome:
            ET.SubElement(case, outcome)
    return ET.ElementTree(root)


def stub(monkeypatch, cases, role_branch="codex/a1.1"):
    monkeypatch.setenv("GITHUB_HEAD_REF", role_branch)
    monkeypatch.setattr(check, "base_commit", lambda _: "0" * 40)
    monkeypatch.setattr(check, "changes", lambda _: [])
    monkeypatch.setattr(check, "check_sensitive", lambda: [])
    monkeypatch.setattr(check, "targets", lambda _: ([], ["."]))
    monkeypatch.setattr(
        check,
        "run_pytest",
        lambda _: (1 if any(c[2] for c in cases) else 0, junit(cases)),
    )


def test_other_role_failure_is_shared(monkeypatch):
    stub(
        monkeypatch,
        [
            ("test_d0", "test_seed", "failure"),
            ("tests.steps.a1_1.test_x", "test_t1_a", None),
        ],
    )
    assert check.main(["all"]) == check.SHARED


def test_own_failure_is_code(monkeypatch):
    stub(monkeypatch, [("tests.steps.a1_1.test_x", "test_t1_a", "failure")])
    assert check.main(["all"]) == check.CODE


def test_skip_is_not_pass(monkeypatch):
    stub(monkeypatch, [("tests.steps.a1_1.test_x", "test_t1_a", "skipped")])
    assert check.main(["all"]) == check.CODE


def test_all_pass(monkeypatch):
    stub(monkeypatch, [("test_d0", "test_seed", None)])
    assert check.main(["all"]) == check.OK


def test_missing_base_is_environment(monkeypatch):
    monkeypatch.setattr(check, "git", lambda *a: None)
    assert check.main(["all", "--base", "origin/nope"]) == check.ENV
