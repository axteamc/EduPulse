"""컨테이너 결과 파일이 읽기 전용이어도 양쪽 기동의 실패를 보존한다."""

import runpy
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace


def test_read_only_junit(monkeypatch):
    check = runpy.run_path("/checker/check.py")

    def compose(cmd, **kwargs):
        if "browser" in cmd and "run" in cmd:
            out = next(a.removesuffix(":/out") for a in cmd if a.endswith(":/out"))
            phase = kwargs["env"]["RESTART"]
            failure = "<failure/>" if phase == "1" else ""
            Path(out, "result.xml").write_text(
                f'<testsuites><testsuite><testcase name="run{phase}">{failure}</testcase></testsuite></testsuites>',
                encoding="utf8",
            )
            return SimpleNamespace(returncode=int(phase))
        return SimpleNamespace(returncode=0)

    def read_only(*args, **kwargs):
        raise PermissionError("container-owned result.xml")

    monkeypatch.setattr(ET.ElementTree, "write", read_only)
    monkeypatch.setattr(subprocess, "run", compose)
    monkeypatch.setattr(subprocess, "check_output", lambda *args, **kwargs: "a" * 40)
    code, tree = check["run_browser"](["screens"], journeys=True)
    assert code == 1
    assert check["read_junit"](tree) == (2, {"run0"}, ["None::run1 failure"])
