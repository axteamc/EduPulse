"""관문 리뷰가 남긴 시험. 지적이 고쳐지면 통과한다."""

import json
import os
from pathlib import Path
import re
import subprocess
import zipfile

import pytest
import release

SITE = Path("/release")
ZIP = Path("/out/release.zip")


def judged(ident, **change):
    """검수와 표시가 끝난 상태에서 한 항목을 판정한다."""
    path = SITE / "docs/submission/manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    (item,) = [x for x in manifest["items"] if x["id"] == ident]
    item.update({"state": "완료", "reviewed": "2026-12-01"} | change)
    result = release.verify_release(manifest, SITE)
    (entry,) = [x for x in result.entries if x.id == ident]
    return entry, result.errors


@pytest.mark.parametrize(
    "ident,ref",
    [
        ("slack-arrival", "tests/e2e/receiver.py"),
        ("email-arrival", "tests/e2e/receiver.py"),
        ("live-model", "docs/evidence/B/B3.1-new-3.json"),
        ("nfr06-human", "docs/evidence/B/B2.2.md"),
        ("deploy", "docs/operations/deploy.md"),
        ("deploy", "https://"),
        ("deploy", "."),
    ],
)
def test_gate_t3_relabelled_mock_is_not_real(ident, ref):
    """모의 결과의 종류 표시만 `실제`로 바꾸거나 빈 근거를 적어도 완료가 되면 안 된다."""
    entry, errors = judged(ident, evidence=[{"kind": "실제", "ref": ref}])
    assert entry.state == "미완료"
    assert errors


def test_gate_t2_partial_document_is_open():
    """본문이 `일부 작성`인 제출물은 검수일이 있어도 완료가 아니다."""
    guide = "개발산출물/부록/구축_운영_가이드.md"
    text = (SITE / guide).read_text(encoding="utf-8")
    assert "> 상태: 일부 작성" in text
    entry, errors = judged("S4")
    assert entry.state == "미완료"
    assert errors


@pytest.mark.parametrize(
    "name", ["server/.envrc", "server/.env-prod", "web/.env_local", "docs/api.log.1"]
)
def test_gate_g3_env_and_log_names(name):
    """.gitignore와 기록 §1은 `.env*` 전체와 로그를 막는다."""
    kinds = {x.partition(": ")[0] for x in release.scan_file(name, b"x")}
    assert kinds & {"환경 파일", "자료·키·로그 파일"}


@pytest.mark.parametrize(
    "name,line",
    [
        ("compose.llm.yaml", "      LLM_API_KEY: {}"),
        ("docs/operations/deploy.md", "LLM_API_KEY={}"),
        ("docs/operations/deploy.md", "CURSOR_SECRET={}"),
        (".env.example", "export LLM_API_KEY={}"),
    ],
)
def test_gate_g3_env_key_value(name, line):
    """이 앱의 비밀 환경값이 제공자 접두사 없이 적혀도 찾는다."""
    value = "Zq7" * 8
    assert release.scan_file(name, line.format(value).encode())


def test_gate_g3_index_is_scanned(tmp_path):
    """RELEASE.json 안의 비밀값도 혼입이다."""
    changed = tmp_path / "index.zip"
    with zipfile.ZipFile(ZIP) as old, zipfile.ZipFile(changed, "w") as new:
        for name in old.namelist():
            data = old.read(name)
            if name == release.INDEX:
                note = {"note": "gh" + "p_" + "a1B2" * 9}
                data = json.dumps(json.loads(data) | note).encode()
            new.writestr(name, data)
    assert release.inspect(changed)


def test_gate_g3_untracked_file_stays_out(tmp_path, monkeypatch):
    """git status가 미추적 파일을 숨기는 설정이어도 제출용 ZIP에 미추적 파일이 없다."""
    for name in ("README.md", "server/note.py"):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("합성", encoding="utf-8")

    def git(root, command, *args):
        if command == "ls-files":
            hidden = "server/note.py\0" if "--others" in args else ""
            return "README.md\0" + hidden
        if command == "status":
            # status.showUntrackedFiles=no. 옵션을 직접 주면 설정보다 우선한다.
            shown = any(a.startswith(("--untracked-files", "-u")) for a in args)
            return "?? server/note.py\n" if shown and "no" not in args[-1] else ""
        return "a" * 40 + "\n"

    monkeypatch.setattr(release, "git", git)
    out = tmp_path / "out.zip"
    try:
        release.build(tmp_path, out)
    except release.Refused:
        assert not out.exists()
        return
    with zipfile.ZipFile(out) as z:
        assert "server/note.py" not in z.namelist()


def test_gate_g1_reinstall_keeps_env(tmp_path):
    """README 설치 명령을 다시 실행해도 사용자가 고친 .env를 덮어쓰지 않는다."""
    text = (SITE / "README.md").read_text(encoding="utf-8")
    found = re.search(r"<!-- release:install -->\n+```sh\n(.*?)```", text, re.DOTALL)
    assert found
    docker = tmp_path / "bin/docker"
    docker.parent.mkdir()
    docker.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    docker.chmod(0o755)
    (tmp_path / ".env.example").write_bytes((SITE / ".env.example").read_bytes())
    mine = "WEB_PORT=19999\n"
    (tmp_path / ".env").write_text(mine, encoding="utf-8")
    env = dict(os.environ, PATH=f"{docker.parent}:{os.environ['PATH']}")
    subprocess.run(["sh", "-ec", found[1]], cwd=tmp_path, env=env, check=True)
    assert (tmp_path / ".env").read_text(encoding="utf-8") == mine
