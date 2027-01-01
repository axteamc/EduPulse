"""U1 합성 비교표 검산. 입력과 원본 증거는 수정하지 않는다."""

import json
import re
import sys
from datetime import datetime
from decimal import Decimal, DecimalException
from pathlib import Path

TASKS = ("기관 요약", "개인 코칭", "강의 개선")
PHASES = "check select write review delivery"
COUNTS = (
    "reopen retype search latest requests generation_failures unchanged "
    "fact tone action wrong duplicate unapproved rejection retry"
)
FLAGS = "blind approved requested accepted received match"
RATINGS = "quality authority useful"
OUTCOMES = ("완료", "실패", "중단")


def require(ok):
    if not ok:
        raise ValueError


def fields(obj, names):
    require(type(obj) is dict and obj.keys() == set(names.split()))


def unique(items):
    obj = dict(items)
    require(len(obj) == len(items))
    return obj


def number(x):
    require(type(x) in (int, Decimal) and x >= 0)
    return Decimal(x)


def minutes(obj, names):
    fields(obj, names)
    return {k: number(v) for k, v in obj.items()}


def instant(value):
    require(
        re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
            value,
        )
    )
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def key(item):
    require(item["task"] in TASKS)
    c = item["conditions"]
    fields(c, "week data target approver_same deadline quality authority")
    require(c["approver_same"] is True)
    for i in (
        item["case"],
        c["week"],
        c["data"],
        c["target"],
        c["quality"],
        c["authority"],
    ):
        require(type(i) is int and i > 0)
    number(c["deadline"])
    return item["task"], item["case"]


def observation(row):
    fields(
        row,
        f"task case method conditions position start end R P M wait counts outcome next {FLAGS} {RATINGS}",
    )
    for k in FLAGS.split():
        require(type(row[k]) is bool)
    for k in RATINGS.split():
        require(row[k] is None or type(row[k]) is bool)
    require(row["next"] in ("품질", "선별", "작성", "검토", "전달", "대기", "없음"))
    require(row["outcome"] in OUTCOMES)
    counts = row["counts"]
    fields(counts, COUNTS)
    require(all(type(v) is int and v >= 0 for v in counts.values()))
    require(counts["generation_failures"] + counts["unchanged"] <= counts["requests"])
    if row["approved"] and (row["method"] == "C" or counts["requests"]):
        require(counts["generation_failures"] < counts["requests"])
    if counts["unchanged"]:
        require(row["approved"] and counts["unchanged"] == 1)
        if counts["requests"] - counts["generation_failures"] == 1:
            require(not any(counts[k] for k in ("fact", "tone", "action")))
    require(not row["match"] or (row["approved"] and row["received"]))
    if row["outcome"] == "완료":
        require(all(row[k] for k in ("approved", "requested", "received", "match")))
    start = instant(row["start"])
    elapsed = None
    if row["end"] is not None:
        delta = instant(row["end"]) - start
        elapsed = (
            number(
                delta.days * 86400
                + delta.seconds
                + Decimal(delta.microseconds) / 1000000
            )
            / 60
        )
    require((elapsed is not None) == row["match"])
    roles = {}
    for role in "RP":
        phases = row[role]
        fields(phases, PHASES)
        values = [number(v) for v in phases.values() if v is not None]
        roles[role] = sum(values) if len(values) == len(phases) else None
    work = None if None in roles.values() else sum(roles.values())
    return {
        **row,
        **roles,
        "work": work,
        "elapsed": elapsed,
        "M": number(row["M"]),
        "wait": minutes(row["wait"], "model queue person"),
    }


def validate(data):
    fields(data, "setup plan rows weekly")
    require(type(data["weekly"]) is bool)
    setup = minutes(data["setup"], "A B C")
    require(type(data["plan"]) is list and data["plan"] and type(data["rows"]) is list)
    pending = {}
    for plan in data["plan"]:
        fields(plan, "task case conditions order")
        order = plan["order"]
        require(type(order) is str and sorted(order) == list("ABC"))
        for i, m in enumerate(order, 1):
            trial = (*key(plan), m)
            require(trial not in pending)
            pending[trial] = (plan["conditions"], i)
    rows = []
    starts = {}
    for row in data["rows"]:
        obs = observation(row)
        require(type(row["position"]) is int)
        require(
            pending.pop((*key(row), row["method"]))
            == (row["conditions"], row["position"])
        )
        starts.setdefault((row["task"], row["case"]), {})[row["position"]] = instant(
            row["start"]
        )
        rows.append(obs)
    require(not pending)
    for times in starts.values():
        require(times[1] <= times[2] <= times[3])
    return {"setup": setup, "observations": rows, "weekly": data["weekly"]}


def group(rows):
    outcomes = {k: sum(r["outcome"] == k for r in rows) for k in OUTCOMES}
    counts = {k: sum(r["counts"][k] for r in rows) for k in COUNTS.split()}
    times = {
        k: sum(r[k] for r in rows if r[k] is not None)
        for k in ("R", "P", "work", "M", "elapsed")
    }
    valid = {k: sum(r[k] is not None for r in rows) for k in times}
    return {
        **outcomes,
        **times,
        "observed": valid,
        "trials": len(rows),
        "counts": counts,
        "wait": {
            k: sum(r["wait"][k] for r in rows) for k in ("model", "queue", "person")
        },
        "completion": Decimal(outcomes["완료"]) / len(rows),
        "adoption": Decimal(counts["unchanged"]) / counts["requests"]
        if counts["requests"]
        else None,
        "useful": sum(r["useful"] is True for r in rows),
        "rated": sum(r["useful"] is not None for r in rows),
    }


def metric(cases, pair, k, rate):
    values, excluded = {}, {}
    for case, methods in cases.items():
        before, after = (methods[m][k] for m in pair)
        if before is None or after is None:
            excluded[case] = "수신 미확인" if k == "elapsed" else "작업 분 미관측"
        elif rate and before == 0:
            excluded[case] = "비교 전 0분"
        else:
            diff = before - after
            values[case] = diff / before if rate else diff
    ordered = sorted(values.values())
    n = len(ordered)
    return {
        "values": values,
        "excluded": excluded,
        "valid": n,
        "total": len(cases),
        "min": min(ordered, default=None),
        "max": max(ordered, default=None),
        "median": (ordered[(n - 1) // 2] + ordered[n // 2]) / 2 if n else None,
    }


def decision(rows, report, pair):
    if any(r[k] is None for r in rows for k in ("work", "quality", "authority")):
        return "근거 부족"
    if any(
        not r["quality"]
        or not r["authority"]
        or any(r["counts"][k] for k in ("wrong", "duplicate", "unapproved"))
        for r in rows
    ):
        return "미충족"
    if report["C"]["completion"] < report[pair[0]]["completion"]:
        return "미충족"
    return "충족" if report[pair]["work"]["median"] > 0 else "미충족"


def task_summary(rows):
    cases = {}
    for row in rows:
        cases.setdefault(row["case"], {})[row["method"]] = row
    report = {m: group([v[m] for v in cases.values()]) for m in "ABC"}
    for pair in ("AB", "BC", "AC"):
        report[pair] = {
            k + suffix: metric(cases, pair, k, bool(suffix))
            for k in ("work", "elapsed")
            for suffix in ("", "_rate")
        }
    report["overall"] = decision(rows, report, "AC")
    report["ai"] = decision([r for r in rows if r["method"] != "A"], report, "BC")
    return report


def summarize(data):
    tasks = {}
    for task in TASKS:
        rows = [r for r in data["observations"] if r["task"] == task]
        if rows:
            tasks[task] = task_summary(rows)
    saving = sum(t["A"]["work"] - t["C"]["work"] for t in tasks.values())
    justified = (
        data["weekly"]
        and saving > 0
        and all(t["overall"] == "충족" for t in tasks.values())
    )
    return {
        **data,
        "tasks": tasks,
        "payback_weeks": data["setup"]["C"] / saving if justified else None,
    }


def audit(data):
    """D2.1 초기 대조표만 검사한다. 실제 검수·사용 승인은 별도 절차다."""
    fields(data, "items pending")
    pending = data["pending"]
    fields(pending, "현행 모델 전달 제출 서약 환경")
    for record in pending.values():
        fields(record, "reference remaining")
        require(all(type(v) is str and v.strip() for v in record.values()))
    expected = [str(n) for n in range(1, 14)] + [f"S{n}" for n in range(1, 8)]
    require(type(data["items"]) is list)
    seen = []
    for item in data["items"]:
        fields(item, "id title owner reference reviewed actual remaining")
        require(item["reviewed"] is None and item["actual"] is None)
        for k in ("title", "owner", "reference", "remaining"):
            require(type(item[k]) is str and item[k].strip())
        seen.append(item["id"])
    require(sorted(seen) == sorted(expected))
    return {
        "open": expected,
        "pending": list(pending),
        "submission": "미확정",
        "real_data_allowed": False,
    }


def reject(_):
    raise ValueError


def main(args):
    try:
        is_audit = len(args) == 2 and args[0] == "--audit"
        require(is_audit or len(args) == 1)
        data = json.loads(
            Path(args[-1]).read_text(encoding="utf-8"),
            object_pairs_hook=unique,
            parse_float=Decimal,
            parse_constant=reject,
        )
        output = json.dumps(
            audit(data) if is_audit else summarize(validate(data)),
            ensure_ascii=False,
            default=str,
        )
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        DecimalException,
        OverflowError,
        RecursionError,
    ):
        print("입력 오류", file=sys.stderr)
        return 1
    print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
