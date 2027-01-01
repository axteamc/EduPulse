"""제출 점검과 제출 ZIP. 표준 라이브러리만 쓴다.

    python tools/release.py check                  제출물·외부 항목 상태
    python tools/release.py zip <파일> [--trial]   추적 파일로 ZIP 생성 후 혼입 검사
    python tools/release.py inspect <ZIP>          ZIP 혼입 검사
    python tools/release.py smoke <웹 주소>        배포 점검(실제 로그인)

형식 오류·혼입·점검 실패는 1로 끝난다. 외부 항목이 미완료인 것은 목록에만 남긴다.
"""

import argparse
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import unicodedata
import urllib.error
from urllib.parse import urlsplit
import urllib.request
import zipfile
import zlib

SECRETS = {
    "개인 키": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "AWS 키": r"\bAKIA[0-9A-Z]{16}\b",
    "GitHub 토큰": r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})",
    "Google 키": r"\bAIza[0-9A-Za-z_-]{35}",
    "LLM 키": r"\bsk-[A-Za-z0-9_-]{32,}",
    "Slack 토큰": r"\bxox[abprs]-[0-9A-Za-z-]{20,}",
    "Slack 웹훅": r"hooks\.slack\.com/services/T[A-Z0-9]{8,}/B[A-Z0-9]{8,}/[A-Za-z0-9]{20,}",
}
DATA_SUFFIXES = frozenset(
    ".csv .tsv .xls .xlsx .parquet .feather .pkl .jsonl .ndjson .sqlite .sqlite3 .db "
    ".dump .bak .zip .gz .7z .tar .pem .p12 .key".split()
)

APP = Path(__file__).resolve().parents[1]
MANIFEST = "docs/submission/manifest.json"
INDEX = "RELEASE.json"
KST = timezone(timedelta(hours=9))
DONE, OPEN = "완료", "미완료"
SCOPES = ("제출", "운영팀 한정", "팀 내부")

DELIVERABLES = tuple(f"S{n}" for n in range(1, 8))
EXTERNAL = (
    "deploy",
    "live-model",
    "email-arrival",
    "slack-arrival",
    "security-pledge",
    "submission-form",
    "nfr06-human",
)
# 외부 항목의 실제 근거는 확인한 사람이 여기에 남긴 기록만 인정한다.
RECORDS = "docs/submission/external/"


class Refused(Exception):
    """사용자에게 보일 중단 사유."""


@dataclass(frozen=True)
class Entry:
    id: str
    title: str
    state: str
    reasons: list[str]


@dataclass(frozen=True)
class Checklist:
    entries: list[Entry]
    errors: list[str]


def _inside(name):
    path = PurePosixPath(name)
    return bool(name) and not path.is_absolute() and ".." not in path.parts


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def today():
    """검수일은 한국 날짜로 적는다. 검사하는 PC의 시간대를 따르지 않는다."""
    return datetime.now(KST).date()


def _past_day(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", value):
        return False
    try:
        return date.fromisoformat(value) <= today()
    except ValueError:
        return False


def _format_errors(item):
    bad = [k for k in ("title", "reviewer") if not _text(item.get(k))]
    if item.get("scope") not in SCOPES:
        bad.append("scope")
    if not isinstance(item.get("note", ""), str):
        bad.append("note")
    if item.get("state") not in (DONE, OPEN):
        bad.append("state")
    files = item.get("files")
    if not isinstance(files, list) or not all(_text(f) and _inside(f) for f in files):
        bad.append("files")
    elif not files and item["id"] in DELIVERABLES:
        bad.append("files")
    reviewed = item.get("reviewed", "")
    if reviewed is not None and not _past_day(reviewed):
        bad.append("reviewed")
    evidence = item.get("evidence")
    if not isinstance(evidence, list) or not all(
        isinstance(e, dict)
        and e.get("kind") in ("실제", "모의")
        and _text(e.get("ref"))
        for e in evidence
    ):
        bad.append("evidence")
    return bad


def _recorded(ident, ref, root):
    """실제 대상·확인자·확인일·결과를 적은 이 항목의 기록인지 본다."""
    if ref != f"{RECORDS}{ident}.json":
        return False
    try:
        record = json.loads((root / ref).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (
        isinstance(record, dict)
        and record.get("item") == ident
        and all(_text(record.get(k)) for k in ("target", "checked_by", "result"))
        and _past_day(record.get("checked_on"))
    )


def _found(ident, ref, root):
    if ident in EXTERNAL:
        return _recorded(ident, ref, root)
    if ref.startswith("https://"):
        return bool(urlsplit(ref).hostname)
    return _inside(ref) and (root / ref).is_file()


def _unfinished(path):
    """상태 줄이 있는 문서는 `작성됨`으로 시작해야 완성본이다."""
    status = re.search(r"(?m)^> 상태:[ \t]*(.*)$", path.read_text(encoding="utf-8"))
    if not status or status[1].startswith("작성됨"):
        return ""
    return re.split(r"[.(]", status[1])[0].strip() or "상태 없음"


def _open_reasons(item, root):
    reasons = []
    for name in item["files"]:
        path = root / name
        if not path.exists():
            reasons.append("파일 없음: " + name)
        elif path.suffix == ".md" and (status := _unfinished(path)):
            reasons.append(f"완성되지 않은 문서({status}): {name}")
    if item["reviewed"] is None:
        reasons.append("검수일 없음")
    if not any(
        e["kind"] == "실제" and _found(item["id"], e["ref"], root)
        for e in item["evidence"]
    ):
        mock = any(e["kind"] == "모의" for e in item["evidence"])
        reasons.append("실제 근거 없음" + ("(모의 결과만 있음)" if mock else ""))
    if item["state"] == OPEN:
        reasons.append(item.get("note") or "완료로 표시하지 않음")
    return reasons


def verify_release(manifest, root=APP) -> Checklist:
    """표시와 별개로 파일·검수일·근거를 보고 상태를 다시 정한다."""
    items = manifest.get("items") if isinstance(manifest, dict) else None
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        return Checklist([], ["manifest: items 형식 오류"])
    entries, errors = [], []
    known = DELIVERABLES + EXTERNAL
    seen = set()
    for item in items:
        ident = item.get("id")
        if ident not in known:
            errors.append(f"{ident}: 모르는 항목")
            continue
        if ident in seen:
            errors.append(f"{ident}: 항목 중복")
            continue
        seen.add(ident)
        title = str(item.get("title", ""))
        if bad := _format_errors(item):
            errors.append(f"{ident}: 형식 오류({', '.join(bad)})")
            entries.append(Entry(ident, title, OPEN, ["형식 오류"]))
            continue
        reasons = _open_reasons(item, root)
        if reasons and item["state"] == DONE:
            errors.append(f"{ident}: 완료 표시와 점검 결과가 다름")
        entries.append(Entry(ident, title, OPEN if reasons else DONE, reasons))
    errors += [f"{ident}: 항목 없음" for ident in known if ident not in seen]
    return Checklist(entries, errors)


# ZIP에 넣는 범위. 목록에 없는 것은 넣지 않는다.
FILES = {
    "README.md",
    "프로젝트_소개.md",
    ".env.example",
    "compose.yaml",
    "compose.llm.yaml",
    "compose.release.yaml",
    "개발산출물/README.md",
}
FOLDERS = ("contracts/", "server/", "web/", "tests/", "tools/", "docs/")
DOCS = re.compile(r"개발산출물/(?:0[0-8]_[^/]+|부록/[^/]+|명세/[^/]+)\.md")
# 팀 내부 규칙과 사설 주소가 든 명세
WITHHELD = {"개발산출물/부록/팀_협업_규칙.md", "개발산출물/명세/FR-04_실모델_연결.md"}


def included(name):
    name = unicodedata.normalize("NFC", name)
    return name not in WITHHELD and bool(
        name in FILES or name.startswith(FOLDERS) or DOCS.fullmatch(name)
    )


CONTENT = SECRETS | {
    # 값이 변수 참조나 함수 호출이면 걸리지 않는다.
    "환경 비밀값": (
        r"\b[A-Z][A-Z0-9_]*(?:KEY|SECRET|PASSWORD|TOKEN)[\"']?[ \t]*[:=][ \t]*[\"']?"
        r"(?P<v>[^\s\"'`$<>{}()\[\],;|]{8,})(?=[\s\"'`,;|]|$)"
    ),
    "접속 비밀번호": r"://(?P<v>[^\s/:@\"'<>{}$]+:[^\s/@\"'<>{}$]+)@",
    "사용자 홈 경로": r"/Users/[\w.-]+|/home/[\w.-]+|[A-Za-z]:\\{1,2}Users\\{1,2}[\w.-]+",
    "사설 주소": (
        r"(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])"
        r"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d{1,3}\.\d{1,3}(?![\d.])"
        r"|\b[\w-]+(?:\.[\w-]+)*\.ts\.net\b"
    ),
}
ARCHIVES = (
    b"PK\x03\x04",
    b"PK\x05\x06",
    b"\x1f\x8b",
    b"BZh",
    b"\xfd7zXZ",
    b"7z\xbc\xaf",
    b"Rar!",
    b"SQLite format 3",
    b"PGDMP",
)
COLUMNS = set(
    "event_id user_id org_id course_id session_id device_type event_name event_time "
    "progress_rate".split()
)
IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico"}
CACHES = {"__pycache__", "node_modules", ".venv", ".git", ".pytest_cache", "dist"}

# 값까지 정확히 같을 때만 허용한다. 시험 컨테이너 안에서만 쓰는 로컬 DB 비밀번호다.
LOCAL_DB = {"postgres:local-owner-only", "d0_api:local-api-only"}
EXCEPTIONS = {
    ("접속 비밀번호", name): LOCAL_DB
    for name in """
server/app/settings.py
tests/contracts/d0_3/test_atomic.py
tests/delivery/message/test_message.py
tests/hardening/b/states/support.py
tests/monitoring/summary/test_summary.py
tests/steps/b1_1/test_b1_1.py
tests/steps/b1_1/test_gate_rate_limit_idempotency.py
tests/steps/b1_1/test_gate_security_and_concurrency.py
tests/steps/b1_1/test_gate_validation_and_contract.py
tests/steps/b1_2/test_b1_2.py
tests/steps/b1_2/test_gate_contracts_and_edges.py
tests/steps/b2_1/test_b2_1.py
tests/steps/b2_1/test_gate_auth_and_isolation.py
tests/steps/b2_1/test_gate_idempotency_and_concurrency.py
tests/steps/b2_1/test_gate_state_and_validation.py
tests/steps/c1_1/test_c1_1.py
tests/steps/c1_1/test_gate_contracts.py
tests/steps/c1_2/conftest.py
tests/steps/c1_2/test_c1_2.py
tests/steps/c2_1/test_c2_1.py
tests/support/effects.py
""".split()
} | {
    # 접속 주소 거절 시험의 가짜 값
    ("접속 비밀번호", "tests/steps/d0_4/test_d0_4.py"): {"u:p"},
    ("접속 비밀번호", "tools/test_check.py"): {"u:p"},
    # 허용 호스트 시험의 가짜 이름
    ("사설 주소", "tests/steps/b3_1/test_config.py"): {"lab.ts.net", "other.ts.net"},
    ("사설 주소", "tools/release.py"): {"lab.ts.net", "other.ts.net"},
    # 로컬 Compose와 시험에서만 쓰는 값
    ("환경 비밀값", "compose.yaml"): {"local-owner-only", "local-api-only"},
    ("환경 비밀값", "tests/hardening/d/restore/compose.yaml"): {
        "local-owner-only",
        "local-api-only",
    },
    ("환경 비밀값", "server/app/settings.py"): {
        "local-cursor-secret-not-for-production"
    },
    ("환경 비밀값", "tests/steps/b3_1/test_config.py"): {"secret-marker"},
    ("환경 비밀값", "tests/steps/d0_4/test_d0_4.py"): {
        "a-real-secret-from-the-environment"
    },
}


def _has_rows(text):
    """원본 9개 열 머리글 바로 뒤에 자료 행이 이어지는지 본다."""
    lines = [line for line in text.splitlines() if line.strip()]
    for head, following in zip(lines, lines[1:]):
        for sep in ",\t;|":
            cells = {c.strip(" \"'\ufeff").lower() for c in head.split(sep)}
            if COLUMNS <= cells and following.count(sep) >= len(COLUMNS) - 1:
                return True
    return False


def _name_kinds(name):
    path = PurePosixPath(name.lower())
    env = re.search(r"^\.env|(^|\.)env(\.|$)", path.name)
    if path.name != ".env.example" and env:
        # web/vite-env.d.ts 같은 이름은 걸리지 않는다.
        yield "환경 파일"
    # api.log.1처럼 뒤에 번호가 붙은 이름도 본다.
    if set(path.suffixes) & (DATA_SUFFIXES | {".log"}):
        yield "자료·키·로그 파일"
    if CACHES & set(path.parts) or not included(name):
        yield "허용 목록 밖"


def content_kinds(name, data):
    kinds = []
    if data.startswith(ARCHIVES):
        kinds.append("압축·DB 파일")
    utf16 = data.startswith((b"\xff\xfe", b"\xfe\xff"))
    text = data.decode("utf-16" if utf16 else "utf-8", "ignore")
    for kind, pattern in CONTENT.items():
        allowed = EXCEPTIONS.get((kind, name), set())
        for match in re.finditer(pattern, text):
            if (match.groupdict().get("v") or match.group()) not in allowed:
                kinds.append(kind)
                break
    if _has_rows(text):
        kinds.append("원본 형식 행")
    if name == ".env.example" and re.search(
        r"(?m)^\s*(?:export\s+)?\w*(?:KEY|SECRET|PASSWORD|TOKEN|DATABASE_URL)\w*[ \t]*=[ \t]*\S",
        text,
    ):
        kinds.append("비밀값")
    return kinds


def scan_file(name, data):
    """찾은 값은 돌려주지 않고 종류와 파일만 알린다."""
    kinds = [*_name_kinds(name), *content_kinds(name, data)]
    return [f"{kind}: {name}" for kind in kinds]


def _listed(data):
    """RELEASE.json의 파일 목록. 정한 항목 외의 내용이 있으면 형식 오류다."""
    index = json.loads(data)
    if set(index) != {"candidate", "trial", "dirty", "files"}:
        raise ValueError("RELEASE.json 항목")
    if not isinstance(index["files"], dict):
        raise TypeError("RELEASE.json files")
    return index["files"]


def _bad_path(name):
    return not _inside(name) or "\\" in name or ":" in name or name.endswith("/")


def inspect(path) -> list[str]:
    """ZIP 하나를 풀지 않고 검사한다. 비어 있으면 혼입이 없다."""
    found = []
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            hashes = {}
            for info in infos:
                name = info.orig_filename
                if _bad_path(name) or name in hashes:
                    found.append("잘못된 경로: " + name)
                    continue
                if stat.S_ISLNK(info.external_attr >> 16):
                    found.append("심볼릭 링크: " + name)
                data = z.read(info)
                hashes[name] = hashlib.sha256(data).hexdigest()
                if name == INDEX:
                    found += [f"{k}: {name}" for k in content_kinds(name, data)]
                else:
                    found += scan_file(name, data)
            listed = _listed(z.read(INDEX))
    except (
        # RuntimeError는 암호화된 ZIP, zlib.error는 손상된 압축 자료다.
        *(zipfile.BadZipFile, zlib.error, RuntimeError, EOFError),
        *(KeyError, TypeError, ValueError, OSError),
    ) as exc:
        return [*found, f"ZIP 형식 오류: {type(exc).__name__}"]
    del hashes[INDEX]
    found += [
        "목록 불일치: " + name
        for name in sorted(hashes.keys() | listed.keys())
        if hashes.get(name) != listed.get(name)
    ]
    return found


def pack(root, names, sha, dirty, out, *, trial):
    """허용 목록의 파일만 묶고 후보 SHA와 파일별 해시를 함께 넣는다."""
    if dirty and not trial:
        raise Refused("커밋하지 않은 변경이 있어 제출용 ZIP을 만들지 않음")
    names = sorted(filter(included, names))
    for name in names:
        if (root / name).is_symlink():
            raise Refused("심볼릭 링크: " + name)
    files = {}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in names:
            data = (root / name).read_bytes()
            files[name] = hashlib.sha256(data).hexdigest()
            z.writestr(name, data)
        index = {"candidate": sha, "trial": trial, "dirty": dirty, "files": files}
        z.writestr(INDEX, json.dumps(index, ensure_ascii=False, indent=1))


def unpack(path, folder):
    if found := inspect(path):
        raise Refused("혼입 검사 실패\n  " + "\n  ".join(found))
    with zipfile.ZipFile(path) as z:
        z.extractall(folder)


def git(root, *args):
    cmd = ["git", "-c", "core.quotepath=false", *args]
    return subprocess.run(
        cmd, cwd=root, check=True, capture_output=True, encoding="utf-8"
    ).stdout


def build(root, out, *, trial=False):
    """root의 현재 후보로 ZIP을 만든다. 검사에 걸리면 파일을 남기지 않는다."""
    # 미추적 파일은 시험용에만 넣는다. 제출용은 후보 커밋의 파일과 같아야 한다.
    extra = ("--others", "--exclude-standard") if trial else ()
    listed = git(root, "ls-files", "-z", "--cached", *extra)
    names = {n for n in listed.split("\0") if n and (root / n).is_file()}
    dirty = bool(git(root, "status", "--porcelain", "--untracked-files=all").strip())
    sha = git(root, "rev-parse", "HEAD").strip()
    pack(root, names, sha, dirty, out, trial=trial)
    if found := inspect(out):
        Path(out).unlink()
        raise Refused("혼입 검사 실패\n  " + "\n  ".join(found))
    return [n for n in names if included(n)]


def smoke(url):
    """웹을 거쳐 실제로 로그인한다. 계정은 SMOKE_EMAIL·SMOKE_PASSWORD로 바꾼다."""
    body = {
        "email": os.environ.get("SMOKE_EMAIL", "r1@example.test"),
        "password": os.environ.get("SMOKE_PASSWORD", "local-demo"),
    }
    request = urllib.request.Request(
        url.rstrip("/") + "/api/v1/auth/login",
        json.dumps(body).encode(),
        {"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except (urllib.error.URLError, OSError):
        return 0


def show_check(path, root):
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"manifest를 읽지 못함: {type(exc).__name__}") from exc
    result = verify_release(manifest, root)
    for x in result.entries:
        print(f"{x.id}: {x.state} · {x.title}")
        for reason in x.reasons:
            print("  - " + reason)
    for error in result.errors:
        print("오류 " + error)
    return 1 if result.errors else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="제출 점검과 제출 ZIP")
    sub = ap.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check")
    check.add_argument("manifest", nargs="?", type=Path)
    check.add_argument("--root", type=Path, default=APP)
    make = sub.add_parser("zip")
    make.add_argument("path", type=Path)
    make.add_argument("--trial", action="store_true")
    sub.add_parser("inspect").add_argument("path", type=Path)
    sub.add_parser("smoke").add_argument("url")
    args = ap.parse_args(argv)
    try:
        if args.command == "check":
            return show_check(args.manifest or args.root / MANIFEST, args.root)
        if args.command == "smoke":
            status = smoke(args.url)
            print(f"로그인 점검: {status or '연결 실패'}")
            return 0 if status == 200 else 1
        if args.command == "inspect":
            found = inspect(args.path)
            print("\n".join(found) or "혼입 0건")
            return 1 if found else 0
        names = build(APP, args.path, trial=args.trial)
        images = [n for n in names if PurePosixPath(n).suffix in IMAGES]
        print(f"파일 {len(names)}개. 사람이 볼 이미지 {len(images)}개:")
        print("\n".join(sorted(images)))
        return 0
    except Refused as exc:
        print(f"중단: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
