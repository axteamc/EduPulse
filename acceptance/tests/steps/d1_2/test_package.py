"""제출물 점검과 ZIP 혼입 검사. 실행기가 푼 패키지(/release)와 /out의 ZIP을 쓴다."""

import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import stat
import zipfile

import pytest
import release

SITE = Path("/release")
ZIP = Path("/out/release.zip")
DELIVERABLES = [f"S{n}" for n in range(1, 8)]
EXTERNAL = [
    "deploy",
    "live-model",
    "email-arrival",
    "slack-arrival",
    "security-pledge",
    "submission-form",
    "nfr06-human",
]


@pytest.fixture
def manifest():
    path = SITE / "docs/submission/manifest.json"
    return json.loads(path.read_text(encoding="utf-8"))


def item(manifest, ident):
    (found,) = [x for x in manifest["items"] if x["id"] == ident]
    return found


def entry(manifest, ident, root=SITE):
    (found,) = [
        x for x in release.verify_release(manifest, root).entries if x.id == ident
    ]
    return found


def finished(manifest, ident):
    """실제 근거와 검수가 모두 있는 항목. 완료 판정의 양성 대조군이다."""
    target = item(manifest, ident)
    target.update(
        files=["README.md"],
        reviewed="2026-12-01",
        state="완료",
        evidence=[{"kind": "실제", "ref": "README.md"}],
    )
    return target


def test_t2_seven_deliverables(manifest):
    result = release.verify_release(manifest, SITE)
    assert result.errors == []
    assert [x.id for x in result.entries] == DELIVERABLES + EXTERNAL
    for ident in DELIVERABLES:
        found = item(manifest, ident)
        assert found["files"] and found["reviewer"] and found["scope"]
        assert all((SITE / name).exists() for name in found["files"])
        # 사람이 검수하기 전이다.
        assert entry(manifest, ident).state == "미완료"
        assert "검수일 없음" in entry(manifest, ident).reasons


def test_t2_complete_control(manifest):
    finished(manifest, "S1")
    result = release.verify_release(manifest, SITE)
    assert result.errors == []
    assert (result.entries[0].state, result.entries[0].reasons) == ("완료", [])


@pytest.mark.parametrize(
    "change,reason",
    [
        ({"files": ["README.md", "없는_파일.md"]}, "파일 없음: 없는_파일.md"),
        ({"reviewed": None}, "검수일 없음"),
        ({"evidence": []}, "실제 근거 없음"),
        ({"evidence": [{"kind": "실제", "ref": "없는_근거.md"}]}, "실제 근거 없음"),
        ({"files": ["개발산출물/부록/발표_자료.md"]}, "미작성"),
        ({"files": ["개발산출물/07_테스트_결과서.md"]}, "일부 작성"),
        ({"files": ["개발산출물/03_데이터_조사_정의서.md"]}, "미실시"),
        ({"evidence": [{"kind": "실제", "ref": "https://"}]}, "실제 근거 없음"),
        ({"evidence": [{"kind": "실제", "ref": "docs"}]}, "실제 근거 없음"),
    ],
)
def test_t2_incomplete(manifest, change, reason):
    finished(manifest, "S1").update(change)
    result = release.verify_release(manifest, SITE)
    assert result.entries[0].state == "미완료"
    assert any(reason in x for x in result.entries[0].reasons)
    assert result.errors == ["S1: 완료 표시와 점검 결과가 다름"]
    assert len(result.entries) == 14


@pytest.mark.parametrize(
    "field,value",
    [
        ("reviewer", " "),
        ("scope", ""),
        ("scope", "아무나"),
        ("note", 3),
        ("reviewed", "20261201"),
        ("state", "확인"),
        ("reviewed", "어제"),
        ("reviewed", "2999-01-01"),
        ("files", []),
        ("files", ["../README.md"]),
        ("files", ["/etc/hosts"]),
        ("evidence", [{"kind": "추정", "ref": "README.md"}]),
        ("evidence", "README.md"),
    ],
)
def test_t2_bad_field(manifest, field, value):
    item(manifest, "S1")[field] = value
    result = release.verify_release(manifest, SITE)
    assert [x.partition(":")[0] for x in result.errors] == ["S1"]
    assert result.entries[0].state == "미완료"
    assert len(result.entries) == 14


def test_t2_review_date_uses_korean_day(manifest, monkeypatch):
    """UTC 저녁에는 한국이 이미 다음 날이다."""

    class Evening(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 25, 16, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(release, "datetime", Evening)
    for day, errors in (("2026-12-26", 0), ("2026-12-27", 1)):
        finished(manifest, "S1")["reviewed"] = day
        assert len(release.verify_release(manifest, SITE).errors) == errors


def test_t2_missing_field_and_items(manifest):
    broken = copy.deepcopy(manifest)
    del item(broken, "S1")["reviewer"]
    assert release.verify_release(broken, SITE).errors
    removed = copy.deepcopy(manifest)
    removed["items"].remove(item(removed, "S7"))
    result = release.verify_release(removed, SITE)
    assert result.errors == ["S7: 항목 없음"]
    assert len(result.entries) == 13
    twice = copy.deepcopy(manifest)
    twice["items"].append(item(twice, "S2"))
    assert release.verify_release(twice, SITE).errors == ["S2: 항목 중복"]
    extra = copy.deepcopy(manifest)
    extra["items"].append(item(extra, "S2") | {"id": "S8"})
    assert release.verify_release(extra, SITE).errors == ["S8: 모르는 항목"]
    for wrong in (None, [], {"items": None}, {"items": ["S1"]}):
        assert release.verify_release(wrong, SITE).errors


def recorded(root, ident, **change):
    """실제 확인 기록이 있는 저장소. 외부 항목 완료 판정의 양성 대조군이다."""
    ref = f"docs/submission/external/{ident}.json"
    record = dict(
        item=ident,
        target="합성 대상",
        checked_by="합성 확인자",
        checked_on="2026-12-01",
        result="합성 결과",
    )
    path = root / ref
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record | change), encoding="utf-8")
    (root / "README.md").write_text("합성", encoding="utf-8")
    return [{"kind": "실제", "ref": ref}]


@pytest.mark.parametrize("ident", EXTERNAL)
def test_t3_external_needs_real_evidence(manifest, tmp_path, ident):
    assert entry(manifest, ident).state == "미완료"
    assert entry(manifest, ident).reasons
    target = finished(manifest, ident)
    # 저장소의 다른 파일은 `실제`로 적어도 근거가 아니다.
    assert entry(manifest, ident).state == "미완료"
    target["evidence"] = recorded(tmp_path, ident)
    assert entry(manifest, ident, tmp_path).state == "완료"
    target["evidence"][0]["kind"] = "모의"
    assert entry(manifest, ident, tmp_path).state == "미완료"
    target["evidence"] = [{"kind": "모의", "ref": "README.md"}]
    assert entry(manifest, ident).state == "미완료"
    assert "실제 근거 없음(모의 결과만 있음)" in entry(manifest, ident).reasons
    assert release.verify_release(manifest, SITE).errors


@pytest.mark.parametrize(
    "change",
    [
        {"item": "slack-arrival"},
        {"target": " "},
        {"checked_by": None},
        {"checked_on": "2999-01-01"},
        {"checked_on": None},
        {"result": ""},
    ],
)
def test_t3_incomplete_record(manifest, tmp_path, change):
    target = finished(manifest, "deploy")
    target["evidence"] = recorded(tmp_path, "deploy", **change)
    assert entry(manifest, "deploy", tmp_path).state == "미완료"


def test_t3_exit_codes(manifest, tmp_path, capsys):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert release.main(["check", str(path), "--root", str(SITE)]) == 0
    assert "deploy: 미완료" in capsys.readouterr().out
    item(manifest, "deploy")["state"] = "완료"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert release.main(["check", str(path), "--root", str(SITE)]) == 1


def tamper(tmp_path, name, data, mode=None):
    path = tmp_path / "changed.zip"
    shutil.copyfile(ZIP, path)
    info = zipfile.ZipInfo(name)
    if mode:
        info.external_attr = mode << 16
    with zipfile.ZipFile(path, "a") as z:
        z.writestr(info, data)
    return path


def test_g3_clean_package():
    findings = release.inspect(ZIP)
    assert findings == []
    with zipfile.ZipFile(ZIP) as z:
        listed = json.loads(z.read(release.INDEX))
        names = set(z.namelist())
    assert names == set(listed["files"]) | {release.INDEX}
    assert re.fullmatch("[0-9a-f]{40}", listed["candidate"])
    on_disk = {
        p.relative_to(SITE).as_posix() for p in SITE.rglob("*") if p.is_file()
    } - {".env", "edupulse-sample.csv", ".env.release"}
    assert on_disk == names
    seen = json.loads(Path("/out/observations.json").read_text(encoding="utf-8"))
    assert seen["stages"]["package"] == {"tracked_unchanged": True, "findings": []}


def test_g3_scope():
    with zipfile.ZipFile(ZIP) as z:
        names = set(z.namelist())
    assert {"README.md", ".env.example", "compose.release.yaml"} <= names
    assert "개발산출물/부록/구축_운영_가이드.md" in names
    private = (
        "AGENTS.md CLAUDE.md 개발산출물/인수인계_메모.md 개발산출물/09_진행_현황.md "
        "개발산출물/부록/팀_협업_규칙.md 개발산출물/명세/FR-04_실모델_연결.md "
        "개발산출물/내부_결정.md 개발산출물/내부기록/D1.2.md 규칙/QUALITY.md "
        "개발산출물/작업일지/README.md .claude/settings.json .gitignore"
    ).split()
    assert not names & set(private)
    assert not any(map(release.included, private))
    assert not any(n.startswith((".", "규칙/")) for n in names - {".env.example"})


def test_g3_readme_links():
    text = (SITE / "README.md").read_text(encoding="utf-8")
    links = [x for x in re.findall(r"\]\(([^)#]+)", text) if "://" not in x]
    assert links
    assert [x for x in links if not (SITE / x).exists()] == []


HEAD = "event_id,user_id,org_id,course_id,session_id,device_type,event_name,event_time,progress_rate"
# 이 파일 자체가 혼입으로 잡히지 않도록 값을 나눠 적는다.
CASES = {
    "env": (".env", b"A=1"),
    "env-release": ("server/prod.env", b"A=1"),
    "env-bare": ("server/env.prod", b"A=1"),
    "key-name": ("docs/server.pem", b"x"),
    "log": ("docs/api.log", b"x"),
    "csv": ("docs/events.csv", b"x"),
    "private-key": ("docs/a.md", b"-----BEGIN " + b"PRIVATE KEY-----"),
    "token": ("docs/a.md", b"gh" + b"p_" + b"a1B2" * 9),
    "utf16-token": ("docs/a.md", ("gh" + "p_" + "a1B2" * 9).encode("utf-16")),
    "db-password": ("docs/a.md", b"postgresql:/" + b"/app:" + b"hunter22@db/x"),
    "rows": ("docs/a.md", (HEAD + "\nE1,U1,O1,K1,S1,pc,view,t,1\n").encode()),
    "rows-tab": (
        "docs/a.txt",
        (HEAD + "\r\nE1,U1,O1,K1,S1,pc,view,t,1").replace(",", "\t").encode(),
    ),
    "rows-quoted": (
        "docs/a.txt",
        ('"' + HEAD.replace(",", '","') + '"\n' + "x," * 8 + "1").encode("utf-8-sig"),
    ),
    "zip-inside": ("docs/a.bin", b"PK\x03\x04rest"),
    "gzip-inside": ("docs/a.png", b"\x1f\x8brest"),
    "home": ("docs/a.md", b"see /Use" + b"rs/someone/work"),
    "address": ("docs/a.md", b"http://192.1" + b"68.0.7:80"),
    "tailnet": ("docs/a.md", b"http://100.8" + b"7.1.2"),
    "tailnet-name": ("docs/a.md", b"https://box.tail1.ts" + b".net"),
    "escape": ("../a.md", b"x"),
    "absolute": ("/a.md", b"x"),
    "windows-path": ("C:\\a.md", b"x"),
    "unlisted": ("docs/a.md", b"x"),
    "cache": ("server/__pycache__/a.pyc", b"x"),
}


@pytest.mark.parametrize("case", CASES)
def test_g3_contamination(tmp_path, capsys, case):
    name, data = CASES[case]
    before = ZIP.read_bytes()
    path = tamper(tmp_path, name, data)
    findings = release.inspect(path)
    kinds = {x.partition(": ")[0] for x in findings}
    expected = {
        "env": "환경 파일",
        "env-release": "환경 파일",
        "env-bare": "환경 파일",
        "key-name": "자료·키·로그 파일",
        "log": "자료·키·로그 파일",
        "csv": "자료·키·로그 파일",
        "private-key": "개인 키",
        "token": "GitHub 토큰",
        "utf16-token": "GitHub 토큰",
        "db-password": "접속 비밀번호",
        "rows": "원본 형식 행",
        "rows-tab": "원본 형식 행",
        "rows-quoted": "원본 형식 행",
        "zip-inside": "압축·DB 파일",
        "gzip-inside": "압축·DB 파일",
        "home": "사용자 홈 경로",
        "address": "사설 주소",
        "tailnet": "사설 주소",
        "tailnet-name": "사설 주소",
        "escape": "잘못된 경로",
        "absolute": "잘못된 경로",
        "windows-path": "잘못된 경로",
        "unlisted": "목록 불일치",
        "cache": "허용 목록 밖",
    }[case]
    assert expected in kinds
    assert release.main(["inspect", str(path)]) == 1
    # 값은 다시 출력하지 않는다.
    shown = capsys.readouterr().out
    assert "a1B2" not in shown and "hunter22" not in shown and "E1" not in shown
    with pytest.raises(release.Refused):
        release.unpack(path, tmp_path / "out")
    assert not (tmp_path / "out").exists()
    assert ZIP.read_bytes() == before


def test_g3_symlink_and_changed_content(tmp_path):
    link = tamper(tmp_path, "docs/a.md", b"/etc/hosts", stat.S_IFLNK | 0o777)
    assert "심볼릭 링크: docs/a.md" in release.inspect(link)
    swapped = tmp_path / "swapped.zip"
    with zipfile.ZipFile(ZIP) as old, zipfile.ZipFile(swapped, "w") as new:
        for name in old.namelist():
            data = old.read(name)
            new.writestr(name, data + b"\n" if name == "README.md" else data)
    assert release.inspect(swapped) == ["목록 불일치: README.md"]
    broken = tmp_path / "broken.zip"
    broken.write_bytes(ZIP.read_bytes()[:-100])
    assert release.main(["inspect", str(broken)]) == 1


def test_g3_unreadable_zip_has_reason(tmp_path):
    """암호화·압축 손상·목록 형식 오류도 예외 대신 사유로 끝난다."""
    raw = ZIP.read_bytes()
    with zipfile.ZipFile(ZIP) as z:
        first = z.infolist()[0]
        index = json.loads(z.read(release.INDEX))
    # 가운데 디렉터리의 암호화 표시와 첫 파일의 압축 자료를 바꾼다.
    locked = bytearray(raw)
    locked[raw.index(b"PK\x01\x02") + 8] |= 1
    damaged = bytearray(raw)
    start = first.header_offset + 30 + len(first.orig_filename.encode())
    damaged[start : start + 8] = b"\xff" * 8
    for name, data in (("locked", locked), ("damaged", damaged)):
        path = tmp_path / name
        path.write_bytes(data)
        assert any(x.startswith("ZIP 형식 오류") for x in release.inspect(path))
    for change in ({"files": ["README.md"]}, {"note": "x"}):
        path = tmp_path / "index.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr(release.INDEX, json.dumps(index | change))
        assert any(x.startswith("ZIP 형식 오류") for x in release.inspect(path))


def test_g3_refused_link_leaves_no_file(tmp_path):
    (tmp_path / "README.md").symlink_to(ZIP)
    out = tmp_path / "a.zip"
    with pytest.raises(release.Refused):
        release.pack(tmp_path, ["README.md"], "a" * 40, False, out, trial=False)
    assert not out.exists()


def test_g3_env_reference_is_not_secret():
    for line in (
        b"LLM_API_KEY: ${LLM_API_KEY:?required}",
        b'API_KEY = os.environ.get("LLM_API_KEY", "")',
        b"LLM_API_KEY=",
    ):
        assert release.scan_file("docs/a.md", line) == []


def test_g3_exception_is_exact(tmp_path):
    """예외는 파일과 값이 모두 맞을 때만 적용한다."""
    local = b"postgresql:/" + b"/postgres:local-owner-only@db/x"
    for name, data in (
        ("server/app/settings.py", local.replace(b"local-owner-only", b"other")),
        ("server/app/other.py", local),
    ):
        assert f"접속 비밀번호: {name}" in release.scan_file(name, data)
    assert release.scan_file("server/app/settings.py", local) == []
    assert (
        release.scan_file(".env.example", b"LLM_API_KEY=" + b"\nD0_PORT=18080\n") == []
    )
    assert release.scan_file(".env.example", b"LLM_API_KEY=abc\n") == [
        "비밀값: .env.example"
    ]


def test_g3_dirty_tree_is_trial_only(tmp_path):
    (tmp_path / "README.md").write_text("합성", encoding="utf-8")
    out = tmp_path / "a.zip"
    sha = "a" * 40
    with pytest.raises(release.Refused):
        release.pack(tmp_path, ["README.md"], sha, True, out, trial=False)
    assert not out.exists()
    release.pack(tmp_path, ["README.md"], sha, True, out, trial=True)
    with zipfile.ZipFile(out) as z:
        index = json.loads(z.read(release.INDEX))
    assert index["trial"] is True
    release.pack(tmp_path, ["README.md"], sha, False, out, trial=False)
    with zipfile.ZipFile(out) as z:
        assert json.loads(z.read(release.INDEX))["trial"] is False
