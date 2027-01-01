import json
from pathlib import Path

import pytest

CASES = json.loads(Path(__file__).with_name("message.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_message_matches_shared_cases(case):
    from modules.delivery.message import render_message

    assert render_message(case["facts"], case["body"]) == case["message"]


@pytest.mark.parametrize(
    "facts",
    [
        {},
        {"rendererVersion": "v3"},
        {"rendererVersion": "v2"},
        CASES[0]["facts"] | {"metrics": {"observed": 1}},
        CASES[0]["facts"] | {"weekStart": "02.17"},
        CASES[0]["facts"]
        | {"metrics": CASES[0]["facts"]["metrics"] | {"activeRate": "x"}},
        CASES[3]["facts"] | {"personal": {"gapDays": 1, "lastActive": None}},
    ],
)
def test_message_refuses_unknown_or_broken_facts(facts):
    from modules.delivery.message import render_message

    with pytest.raises(ValueError):
        render_message(facts, "본문")
