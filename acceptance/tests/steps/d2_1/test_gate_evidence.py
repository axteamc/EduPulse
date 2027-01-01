"""U1에서 서로 모순되는 관측값을 정상 시행으로 집계할 수 없다."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
if ROOT.name == "acceptance":
    ROOT = ROOT.parent
CLI = Path("/checker/effect.py") if ROOT == Path("/app") else ROOT / "tools/effect.py"


def comparison():
    data = json.loads((ROOT / "docs/effect/sample.json").read_text())
    rows = {
        r["method"]: r
        for r in data["rows"]
        if r["task"] == "기관 요약" and r["case"] == 1
    }
    return data, rows


def reject(tmp_path, data):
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
    assert result.returncode != 0
    assert result.stdout == "" and result.stderr == "입력 오류\n"


@pytest.mark.parametrize("edit", ["fact", "tone", "action"])
def test_gate_edited_only_draft_cannot_be_unchanged(tmp_path, edit):
    data, rows = comparison()
    counts = rows["C"]["counts"]
    counts.update(requests=1, unchanged=1, tone=0, rejection=0, retry=0)
    counts[edit] = 1
    reject(tmp_path, data)


def test_gate_no_model_request_for_approved_c(tmp_path):
    data, rows = comparison()
    rows["C"]["counts"].update(requests=0, retry=0, rejection=0, tone=0)
    reject(tmp_path, data)


def test_gate_position_conflicts_with_observed_start(tmp_path):
    data, rows = comparison()
    # 계획과 position은 ABC지만 실제 시작 순서는 CBA다. 행마다 경과는 여전히 20분이다.
    for key in ("start", "end"):
        rows["A"][key], rows["C"][key] = rows["C"][key], rows["A"][key]
    reject(tmp_path, data)
