import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
if ROOT.name == "acceptance":
    ROOT = ROOT.parent
DOC = ROOT / "docs/effect"
CLI = Path("/checker/effect.py") if ROOT == Path("/app") else ROOT / "tools/effect.py"


def example():
    return json.loads((DOC / "sample.json").read_text())


def invoke(tmp_path, data, error=False, *args):
    path = tmp_path / "SECRET.json"
    raw = json.dumps(data, ensure_ascii=False) if isinstance(data, dict) else data
    path.write_text(raw)
    result = subprocess.run(
        [sys.executable, "-B", CLI, *args, path],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert list(tmp_path.iterdir()) == [path] and path.read_text() == raw
    if error:
        assert result.returncode != 0 and not result.stdout
        assert result.stderr == "입력 오류\n"
        return
    assert result.returncode == 0 and not result.stderr
    return json.loads(result.stdout)


def test_t1_form(tmp_path):
    data = example()
    assert {p["task"] for p in data["plan"]} == {"기관 요약", "개인 코칭", "강의 개선"}
    assert {p["order"] for p in data["plan"]} >= {"ABC", "CBA"}
    out = invoke(tmp_path, data)
    assert out["setup"] == {"A": "2", "B": "10", "C": "15"}
    assert len(out["observations"]) == 18
    row = out["observations"][0]
    assert (row["R"], row["P"], row["work"], row["elapsed"]) == ("10", "4", "14", "20")
    assert row["M"] == "2" and row["wait"]["queue"] == "1"


@pytest.mark.parametrize(
    "fault",
    [
        "duplicate",
        "missing",
        "condition",
        "negative",
        "reverse",
        "zone",
        "nan",
        "field",
        "value",
        "duplicate_key",
        "order",
        "bool",
        "empty",
    ],
)
def test_g1_reject_whole_input(tmp_path, fault):
    data = example()
    rows = data["rows"]
    last = rows[-1]
    if fault == "duplicate":
        rows.append(last)
    elif fault == "missing":
        rows.pop()
    elif fault == "condition":
        last["conditions"]["target"] += 1
    elif fault == "negative":
        last["R"]["review"] = -1
    elif fault == "reverse":
        last["start"] = "2099-01-01T00:00:00Z"
    elif fault == "zone":
        last["start"] = "2026-01-01T00:00:00"
    elif fault == "nan":
        last["M"] = float("nan")
    elif fault == "field":
        last["wait"]["SECRET"] = 1
    elif fault == "value":
        last["next"] = "SECRET@example.invalid"
    elif fault == "duplicate_key":
        data = '{"rows":[],' + json.dumps(data)[1:]
    elif fault == "order":
        last["position"] = 1
    elif fault == "bool":
        last["M"] = True
    else:
        data = (DOC / "form.json").read_text()
    invoke(tmp_path, data, True)


def pairs(times=((12, 8, 9), (10, 6, 7))):
    data = example()
    data["plan"] = data["plan"][:2]
    data["rows"] = data["rows"][:6]
    for row in data["rows"]:
        for role in "RP":
            row[role] = dict.fromkeys(row[role], 0)
        row["R"]["check"] = times[row["case"] - 1]["ABC".index(row["method"])]
    return data


def summary(tmp_path, data):
    return invoke(tmp_path, data)["tasks"]["기관 요약"]


def test_t2_manual_comparison(tmp_path):
    data = pairs()
    data["weekly"] = True
    out = summary(tmp_path, data)
    for pair, diff in zip(("AB", "BC", "AC"), ("4", "-1", "3"), strict=True):
        metric = out[pair]["work"]
        assert metric["values"] == {"1": diff, "2": diff}
        assert metric["median"] == metric["min"] == metric["max"] == diff
        assert metric["valid"] == metric["total"] == 2
    rate = out["AC"]["work_rate"]
    assert rate["values"] == {"1": "0.25", "2": "0.3"} and rate["median"] == "0.275"
    assert out["overall"] == "충족" and out["ai"] == "미충족"
    assert out["A"]["adoption"] is None
    assert invoke(tmp_path, data)["payback_weeks"] == "2.5"


def test_g2_fast_failure(tmp_path):
    data = pairs()
    bad, good = data["rows"][2:4]
    bad.update(
        outcome="실패",
        approved=False,
        requested=False,
        accepted=False,
        received=False,
        match=False,
        end=None,
    )
    bad["counts"]["generation_failures"] = 1
    good["counts"].update(unchanged=1, tone=0, rejection=0)
    out = summary(tmp_path, data)
    assert out["C"]["adoption"] == out["C"]["completion"] == "0.5"
    assert out["C"]["work"] == "16" and out["C"]["실패"] == 1
    assert out["AC"]["elapsed"]["excluded"] == {"1": "수신 미확인"}
    assert out["overall"] == "미충족"
    bad.update(outcome="중단", approved=True, requested=True, accepted=True)
    bad["counts"]["generation_failures"] = 0
    assert summary(tmp_path, data)["C"]["중단"] == 1
    bad["outcome"] = "완료"
    invoke(tmp_path, data, True)


@pytest.mark.parametrize(
    "field",
    ["quality", "authority", "wrong", "duplicate", "unapproved", "missing", "unrated"],
)
def test_g2_evidence(tmp_path, field):
    data = pairs()
    row = data["rows"][2]
    if field == "missing":
        row["P"]["write"] = None
    elif field == "unrated":
        row["quality"] = None
    elif field in row:
        row[field] = False
    else:
        row["counts"][field] = 1
    out = summary(tmp_path, data)
    assert out["overall"] == (
        "근거 부족" if field in ("missing", "unrated") else "미충족"
    )


def test_g2_zero_tie_odd(tmp_path):
    data = pairs(((0, 2, 2), (6, 4, 4)))
    data["weekly"] = True
    out = summary(tmp_path, data)
    assert out["AC"]["work_rate"]["excluded"] == {"1": "비교 전 0분"}
    assert out["AC"]["work_rate"]["valid"] == 1
    assert out["AC"]["work"]["median"] == "0"
    assert out["overall"] == out["ai"] == "미충족"
    assert invoke(tmp_path, data)["payback_weeks"] is None
    data["plan"].pop()
    del data["rows"][3:]
    assert summary(tmp_path, data)["AC"]["work"]["median"] == "-2"


def checklist():
    return json.loads((DOC / "acceptance.json").read_text())


def test_t3_crosscheck(tmp_path):
    data = checklist()
    manifest = json.loads((DOC.parent / "submission/manifest.json").read_text())
    submissions = {i["id"]: i for i in manifest["items"] if i["id"].startswith("S")}
    expected = [str(i) for i in range(1, 14)] + [f"S{i}" for i in range(1, 8)]
    assert [r["id"] for r in data["items"]] == expected
    for row in data["items"]:
        assert row["owner"] and row["remaining"] and row["title"]
        assert row["reviewed"] is None and row["actual"] is None
        if row["id"] in submissions:
            ref = submissions[row["id"]]
            assert row["title"] == ref["title"] and row["owner"] == ref["reviewer"]
    out = invoke(tmp_path, data, False, "--audit")
    assert out["open"] == expected and out["submission"] == "미확정"
    assert set(out["pending"]) == {"현행", "모델", "전달", "제출", "서약", "환경"}
    assert not out["real_data_allowed"]


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "duplicate",
        "mock",
        "reference",
        "pledge",
        "path",
        "substitute",
        "receipt",
    ],
)
def test_g3_no_promotion(tmp_path, fault):
    data = checklist()
    if fault == "missing":
        data["items"].pop()
    elif fault == "duplicate":
        data["items"][0] = data["items"][1]
    elif fault == "mock":
        data["items"][7]["actual"] = "모의 접수"
    elif fault == "reference":
        data["items"][13].update(reviewed="2026-12-26", actual="참조본")
    else:
        name = {
            "pledge": "서약",
            "path": "환경",
            "substitute": "모델",
            "receipt": "전달",
        }[fault]
        del data["pending"][name]
    invoke(tmp_path, data, True, "--audit")


def test_g1_impossible_approval(tmp_path):
    data = pairs()
    data["rows"][2]["counts"]["generation_failures"] = 1
    invoke(tmp_path, data, True)


def test_t2_wait_and_local_receipt(tmp_path):
    data = pairs()
    # 독립 수신 대역은 승인 문안과 수신 문안을 메모리에서만 대조한다.
    inbox = []
    row = data["rows"][2]
    approved = "합성 승인본"
    assert not inbox
    inbox.append(approved)
    row.update(
        received=bool(inbox), match=inbox == [approved], end="2026-01-01T02:25:30Z"
    )
    row["wait"]["queue"] = 6.5
    row["R"]["check"] = 8.5
    out = summary(tmp_path, data)
    assert out["AC"]["elapsed"]["values"]["1"] == "-5.5"
    assert out["AC"]["work"]["values"]["1"] == "3.5"
    assert out["C"]["wait"]["queue"] == "7.5"
    assert invoke(tmp_path, data)["payback_weeks"] is None
