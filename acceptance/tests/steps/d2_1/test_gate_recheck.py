"""U1 재리뷰. 시간대가 다른 시작 순서와 실패한 초안의 분모를 확인한다."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if ROOT.name == "acceptance":
    ROOT = ROOT.parent
CLI = Path("/checker/effect.py") if ROOT == Path("/app") else ROOT / "tools/effect.py"


def sample():
    return json.loads((ROOT / "docs/effect/sample.json").read_text())


def run_cli(tmp_path, data, *, invalid=False):
    path = tmp_path / "private.json"
    raw = json.dumps(data)
    path.write_text(raw)
    result = subprocess.run(
        [sys.executable, "-B", CLI, path],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=5,
    )
    assert path.read_text() == raw and list(tmp_path.iterdir()) == [path]
    if invalid:
        assert result.returncode != 0 and not result.stdout
        assert result.stderr == "입력 오류\n"
        return
    assert result.returncode == 0 and not result.stderr
    return json.loads(result.stdout)["tasks"]["기관 요약"]


def test_gate_order_uses_instants(tmp_path):
    data = sample()
    middle = data["rows"][1]
    # A는 UTC 00시, C는 02시. B의 현지 시각만 비교하면 두 판정이 모두 뒤집힌다.
    middle.update(start="2026-01-01T01:00:00Z", end="2026-01-01T01:20:00Z")
    data["rows"].reverse()
    assert run_cli(tmp_path, data)["AB"]["elapsed"]["values"]["1"] == "0"
    middle.update(start="2026-01-01T10:00:00+07:00", end="2026-01-01T10:20:00+07:00")
    run_cli(tmp_path, data, invalid=True)


def test_gate_single_success_after_generation_errors(tmp_path):
    data = sample()
    counts = data["rows"][2]["counts"]
    counts.update(
        requests=3, generation_failures=2, unchanged=1, retry=2, rejection=0, tone=0
    )
    assert run_cli(tmp_path, data)["C"]["adoption"] == "0.25"
    counts["fact"] = 1
    run_cli(tmp_path, data, invalid=True)
