"""EduPulse 무상태 검사. 기록을 남기거나 읽지 않고, 지금 코드와 PR 기준 커밋만 본다.

    python tools/check.py A1.1      담당 Step 시험 + 공통 검사
    python tools/check.py all       전체 회귀 + 공통 검사
    python tools/check.py integration   통합 시험(tests/integration, tests/e2e)
    옵션: --base REF   비교 기준 (기본: CI는 PR 기준 브랜치, 로컬은 origin/main과의 공통 조상)
          --static     시험 실행 없이 정적 검사만 (로컬 빠른 확인용. 완료 판정에는 쓰지 않는다)

종료 코드
    0 통과
    1 코드·시험 문제: 직접 고치고 다시 실행한다
    2 실행 환경 문제: Docker·Git·DB 기동 실패. 복구를 시도하고 안 되면 막힌 점에 기록한다
    3 다른 담당 소유 시험만 실패: 내 변경을 빼고도 재현되는지 확인한 뒤 막힌 점에 기록하고 독립 작업을 이어 간다
표준 라이브러리만 쓴다. 시험은 docker compose의 api 컨테이너에서 실제 PostgreSQL과 함께 돈다.
"""

import argparse
import ast
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

APP = Path(__file__).resolve().parents[1]
OK, CODE, ENV, SHARED = 0, 1, 2, 3
MEANING = {
    OK: "통과",
    CODE: "코드·시험 문제",
    ENV: "실행 환경 문제",
    SHARED: "다른 담당 소유 시험 실패",
}

STEP = re.compile(r"^[ABCD](?:\d\.\d|Q[123])$")
# 이미 적용된 스키마와 마이그레이션은 고치지 않고 새 번호로 추가한다.
PROTECTED = ("contracts/schema.sql", "migrations/", "server/migrations/")
SENSITIVE_SUFFIX = {".pem", ".p12", ".key", ".log", ".7z"}
SENSITIVE_PART = {"node_modules", ".venv", ".harness_traces"}
# 주니어가 바꿀 수 있는 경로. 그 밖은 D 담당(공통 코드·검사기·CI·설정)이다.
OWN = {
    "A": (
        "server/modules/ingest/",
        "server/modules/analytics/",
        "web/features/analytics/",
        "tools/import_edu.py",
        "tools/benchmark_ingest.py",
        "tests/perf/",
        "tests/steps/a",
        "docs/evidence/A/",
    ),
    "B": (
        "server/modules/generation/",
        "server/modules/reports/",
        "web/features/reports/",
        "tests/evaluation/",
        "tests/steps/b",
        "docs/evidence/B/",
    ),
    "C": (
        "server/modules/delivery/",
        "server/modules/monitoring/",
        "web/features/delivery/",
        "web/features/monitoring/",
        "tests/delivery/",
        "tests/steps/c",
        "docs/evidence/C/",
    ),
}
COMMON = (
    "개발산출물/명세/",
    "개발산출물/09_진행_현황.md",
    "개발산출물/작업일지/",
)
# PR #6에서 만든 D0.1·D0.2 시험. 시험명 규칙 이전 파일이라 번호 이름을 요구하지 않는다.
LEGACY = {"D0.1": "server/test_d0.py", "D0.2": "server/test_d0.py"}
DB_VARS = ("DATABASE_URL", "TEST_DATABASE_URL", "SQLALCHEMY_DATABASE_URI")
DB_HOSTS = {"localhost", "127.0.0.1", "::1", "db"}
DB_NAME = re.compile(r"/edupulse_(?:test|d0)(?:_[A-Za-z0-9_]+)?")


class Stop(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def git(*args):
    try:
        out = subprocess.run(
            ["git", *args], cwd=APP, capture_output=True, stdin=subprocess.DEVNULL
        )
    except OSError as exc:
        raise Stop(ENV, "git 실행 불가") from exc
    if out.returncode:
        return None
    return out.stdout.decode("utf8", "replace")


def labels(step):
    return ([] if "Q" in step else ["T1", "T2", "T3"]) + ["G1", "G2", "G3"]


def suite_of(step):
    return LEGACY.get(step) or "tests/steps/" + step.lower().replace(".", "_")


def role_of(target, branch):
    """Step 인자나 codex/<step> 브랜치에서 주니어 역할을 읽는다. D와 그 밖은 None."""
    if STEP.match(target):
        letter = target[0]
    else:
        m = re.match(r"^codex/([abcd])(?:\d\.\d|q[123])", branch or "")
        letter = m.group(1).upper() if m else "D"
    return None if letter == "D" else letter


def owner_of(path):
    """경로나 점 표기 모듈 이름의 소유 역할."""
    p = path.replace("\\", "/")
    if "/" not in p and "." in p and not p.endswith(".py"):
        p = p.replace(".", "/")
    p = p.removeprefix("app/")
    m = re.match(r"^tests/steps/([abcd])", p)
    if m:
        return m.group(1).upper()
    for role, prefixes in OWN.items():
        for prefix in prefixes:
            if p.startswith(prefix) or ("server/" + p).startswith(prefix):
                return role
    return "D"


def base_commit(explicit):
    ref = explicit
    if not ref and os.environ.get("GITHUB_BASE_REF"):
        ref = "origin/" + os.environ["GITHUB_BASE_REF"]
    if not ref:
        ref = "origin/main"
    mb = git("merge-base", ref, "HEAD")
    if not mb:
        raise Stop(
            ENV,
            f"비교 기준 {ref}를 찾지 못함. git fetch origin 후 다시 실행 (CI는 fetch-depth 0)",
        )
    return mb.strip()


def changes(base):
    """기준 커밋 대비 바뀐 파일: (상태, 경로). 커밋·스테이징·작업 트리·새 파일을 모두 포함한다."""
    rows = []
    out = git("diff", "--name-status", "--no-renames", "-z", base)
    if out is None:
        raise Stop(ENV, "git diff 실패")
    parts = [x for x in out.split("\0") if x]
    rows += list(zip(parts[0::2], parts[1::2]))
    new = git("ls-files", "-z", "--others", "--exclude-standard") or ""
    rows += [("A", x) for x in new.split("\0") if x]
    return rows


def check_sensitive():
    names = git("ls-files", "-z", "--cached", "--others", "--exclude-standard")
    if names is None:
        raise Stop(ENV, "git ls-files 실패")
    bad = []
    for raw in filter(None, names.split("\0")):
        p = Path(raw.lower())
        if (
            (
                (p.name == ".env" or p.name.startswith(".env."))
                and p.name != ".env.example"
            )
            or p.suffix in SENSITIVE_SUFFIX
            or set(p.parts) & SENSITIVE_PART
            or p.name.startswith("smartwork_edu_events")
        ):
            bad.append(raw)
    return [f"민감·임시 파일 추적: {x}" for x in bad]


def check_protected(rows):
    return [
        f"기존 스키마·마이그레이션 수정({s}): {p} → 새 번호로 추가"
        for s, p in rows
        if s[0] in "MDT" and p.startswith(PROTECTED)
    ]


def check_owner(rows, role):
    if role is None:
        return []
    allowed = OWN[role] + COMMON
    return [
        f"{role} 담당 밖 경로 변경: {p} → 되돌리고, 공통 변경이 필요하면 막힌 점에 기록"
        for _, p in rows
        if not p.startswith(allowed)
    ]


def check_db_env():
    bad = []
    for var in DB_VARS:
        value = os.environ.get(var)
        if not value:
            continue
        url = urlsplit(value)
        if url.hostname not in DB_HOSTS or not DB_NAME.fullmatch(url.path) or url.query:
            bad.append(f"{var}가 격리된 시험 DB가 아님(호스트 {url.hostname})")
    return bad


SAME = (ast.Eq, ast.Is, ast.LtE, ast.GtE)


def vacuous(t):
    """항상 참이라 아무것도 검사하지 않는 단언."""
    if isinstance(t, ast.Constant):
        return bool(t.value)
    if isinstance(t, ast.BoolOp) and isinstance(t.op, ast.Or):
        return any(vacuous(v) for v in t.values)
    if isinstance(t, ast.Compare):
        operands = [t.left, *t.comparators]
        if all(isinstance(o, ast.Constant) for o in operands):
            try:
                return bool(
                    eval(
                        compile(ast.Expression(t), "<assert>", "eval"),
                        {"__builtins__": {}},
                    )
                )
            except Exception:
                return False
        return (
            len(t.ops) == 1
            and isinstance(t.ops[0], SAME)
            and ast.dump(t.left) == ast.dump(t.comparators[0])
        )
    return False


def has_check(fn, helpers=frozenset()):
    for node in ast.walk(fn):
        if isinstance(node, ast.Assert):
            return True
        if isinstance(node, ast.Call):
            f = node.func
            name = (
                f.attr
                if isinstance(f, ast.Attribute)
                else f.id
                if isinstance(f, ast.Name)
                else ""
            )
            if name.startswith(("assert", "fail", "raises")) or name in helpers:
                return True
    return False


def test_files(paths):
    files = []
    for rel in paths:
        p = APP / rel
        if p.is_file():
            files.append(p)
        elif p.is_dir():
            files += sorted(
                x for x in p.rglob("*.py") if x.name.startswith(("test_", "conftest"))
            )
    return files


def check_tests(files):
    """빈 단언·자기 비교·단언 없는 시험을 거절한다. 시험 함수 이름 목록을 돌려준다."""
    problems, names, trees, helpers = [], set(), [], set()
    for f in files:
        rel = f.relative_to(APP).as_posix()
        try:
            tree = ast.parse(f.read_text(encoding="utf-8-sig"))
        except SyntaxError as exc:
            problems.append(f"구문 오류 {rel}:{exc.lineno}")
            continue
        trees.append((rel, tree))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assert) and vacuous(node.test):
                problems.append(f"항상 참인 단언 {rel}:{node.lineno}")
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and has_check(
                node
            ):
                helpers.add(node.name)
    for rel, tree in trees:
        for node in ast.walk(tree):
            if isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef)
            ) and node.name.startswith("test"):
                names.add(node.name)
                if not has_check(node, helpers):
                    problems.append(f"단언 없는 시험 {rel}:{node.name}")
    return problems, names


def missing_labels(step, names):
    found = {
        m.group(1).upper() for n in names if (m := re.match(r"^test_([tg][123])_.+", n))
    }
    return sorted(set(labels(step)) - found)


def targets(mode):
    """(호스트에서 검사할 시험 경로, 컨테이너 pytest 대상)."""
    contracts = "tests/contracts/d0_3"
    if mode in ("all", "D0.3"):
        for required in (suite_of("D0.3"), contracts):
            if not (APP / required).is_dir() or not list(
                (APP / required).rglob("test_*.py")
            ):
                raise Stop(CODE, f"D0.3 시험 폴더 없음 또는 비어 있음: {required}")
    if mode == "all":
        host = ["server", "tests"]
        return host, ["."]
    if mode == "integration":
        host = [p for p in ("tests/integration", "tests/e2e") if (APP / p).is_dir()]
        if not host:
            raise Stop(
                CODE, "통합 시험 없음(tests/integration·tests/e2e). D1.1에서 만든다"
            )
        return host, host
    suite = suite_of(mode)
    if not (APP / suite).exists():
        raise Stop(CODE, f"{mode} 시험 폴더 없음. 먼저 만든다: {suite}")
    inside = suite.removeprefix("server/")
    if mode == "D0.3":
        return [suite, contracts], [inside, contracts]
    return [suite], [inside]


def run_pytest(inside):
    try:
        if subprocess.run(["docker", "info"], capture_output=True).returncode:
            raise Stop(ENV, "Docker가 실행 중이 아님")
    except OSError as exc:
        raise Stop(ENV, "docker 명령 없음") from exc
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        cmd = [
            "run",
            "--rm",
            "--build",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
        ]
        if (APP / "tests").is_dir():
            cmd += ["-v", f"{APP / 'tests'}:/app/tests:ro"]
        cmd += [
            "-v",
            f"{APP / 'tools' / 'check.py'}:/checker/check.py:ro",
            "-v",
            f"{out}:/out",
            "api",
            "python",
            "-m",
            "pytest",
            *inside,
            "-q",
            "-p",
            "no:cacheprovider",
            "--import-mode=importlib",
            "-W",
            "error",
            # 외부 라이브러리(starlette→anyio)의 별칭 경고만 제외. 우리 코드의 경고는 오류로 둔다.
            "-W",
            "ignore:The anyio.abc.BlockingPortal alias:DeprecationWarning",
            "--junitxml=/out/result.xml",
        ]
        # A fresh Compose project isolates concurrent runs from local D0 data.
        project = ["docker", "compose", "-p", "check" + os.urandom(8).hex()]
        code = ENV
        try:
            code = subprocess.run(project + cmd, cwd=APP).returncode
        finally:
            if subprocess.run(project + ["down", "-v"], cwd=APP).returncode:
                raise Stop(ENV, "격리 시험 DB 정리 실패: " + project[-1])
            # compose run --rm leaves no API container for down --rmi to find.
            if (
                subprocess.run(
                    ["docker", "image", "rm", project[-1] + "-api"], capture_output=True
                ).returncode
                and code == 0
            ):
                raise Stop(ENV, "격리 시험 이미지 정리 실패: " + project[-1])
        xml = out / "result.xml"
        if not xml.is_file():
            raise Stop(
                ENV,
                f"시험 컨테이너가 결과를 남기지 못함(종료 {code}). DB 기동·이미지 빌드 확인",
            )
        if code == 5:
            raise Stop(CODE, "수집된 시험이 없음")
        return code, ET.parse(xml)


def read_junit(tree):
    passed, failed = set(), []
    cases = tree.findall(".//testcase")
    for case in cases:
        name = case.get("name", "")
        owner = owner_of(case.get("classname") or name)
        bad = [c for c in case if c.tag in ("failure", "error", "skipped")]
        if bad:
            failed.append((owner, f"{case.get('classname')}::{name} {bad[0].tag}"))
        else:
            passed.add(name.split("[")[0])
    return len(cases), passed, failed


def run(argv):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("target")
    ap.add_argument("--base")
    ap.add_argument("--static", action="store_true")
    args = ap.parse_args(argv)
    target = (
        args.target if args.target in ("all", "integration") else args.target.upper()
    )
    if target not in ("all", "integration") and not STEP.match(target):
        raise Stop(CODE, "대상은 A1.1 같은 Step, all, integration 중 하나")
    branch = (
        os.environ.get("GITHUB_HEAD_REF")
        or (git("branch", "--show-current") or "").strip()
    )
    role = role_of(target, branch)
    base = base_commit(args.base)
    rows = changes(base)
    host, inside = targets(target)
    problems, names = check_tests(test_files(host))
    if target in LEGACY:
        names = set()
    elif STEP.match(target):
        miss = missing_labels(target, names)
        if miss:
            problems.append(
                f"{target} 필수 시험 이름 없음: "
                + ", ".join(f"test_{m.lower()}_<의미>" for m in miss)
            )
    problems = (
        check_sensitive()
        + check_protected(rows)
        + check_owner(rows, role)
        + check_db_env()
        + problems
    )
    print(f"기준 {base[:7]} · 변경 {len(rows)}개 · 역할 {role or 'D'} · 대상 {target}")
    if problems:
        for p in problems:
            print("FAIL", p)
        raise Stop(CODE, f"정적 검사 실패 {len(problems)}건")
    print("PASS 정적 검사(민감 파일·보호 경로·담당 경로·DB 격리·단언)")
    if args.static:
        print("SKIP 시험 실행(--static). 완료 판정에는 쓰지 않는다")
        return OK
    code, tree = run_pytest(inside)
    count, passed, failed = read_junit(tree)
    if failed:
        for _, f in failed:
            print("FAIL", f)
        owners = {o for o, _ in failed}
        if role and role not in owners:
            raise Stop(SHARED, f"다른 담당({', '.join(sorted(owners))}) 시험만 실패")
        raise Stop(CODE, f"시험 실패·미실행 {len(failed)}건")
    if code:
        raise Stop(CODE, f"pytest 종료 코드 {code}")
    if STEP.match(target) and target not in LEGACY:
        miss = missing_labels(target, passed)
        if miss:
            raise Stop(CODE, f"필수 시험이 실행되지 않음: {', '.join(miss)}")
    print(f"PASS 시험 {count}건")
    return OK


def main(argv=None):
    try:
        code = run(sys.argv[1:] if argv is None else argv)
        print(f"RESULT {code} {MEANING[code]}")
        return code
    except Stop as stop:
        print(f"RESULT {stop.code} {MEANING[stop.code]}: {stop}")
        return stop.code


if __name__ == "__main__":
    sys.exit(main())
