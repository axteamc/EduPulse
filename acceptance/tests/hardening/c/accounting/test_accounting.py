"""CQ2 이력·비용 대조. 정답은 입력표와 answers의 Decimal 계산으로만 만든다."""

from collections import Counter
from datetime import timedelta, timezone
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, Decimal, localcontext
from uuid import UUID

import pytest

from tests.hardening.c.accounting import answers
from tests.hardening.c.accounting.support import (
    END,
    INSTANTS,
    MICRO,
    START,
    CountingProvider,
    at,
    audit_item,
    call_item,
    call_table,
    ledger,
    run_worker,
)
from tests.support.http import assert_error

KST = timezone(timedelta(hours=9))
UNIT = Decimal("0.00000001")
ALL = (START, END)
# 기간과 건수: 가 호출, 가 감사, 나 호출, 나 감사. 다 기관은 언제나 0건이다.
PERIODS = {
    "all": (ALL, (101, 101, 37, 5)),
    "newest_excluded": ((START, at(1)), (100, 100, 37, 5)),
    "exactly_thirty": ((at(31), at(1)), (30, 30, 4, 2)),
    "tie_only": ((at(40), at(40) + MICRO), (33, 33, 33, 2)),
    "before_split": ((START, at(40)), (29, 29, 0, 1)),
    "after_split": ((at(40), END), (72, 72, 37, 4)),
    "kst": ((START.astimezone(KST), END.astimezone(KST)), (101, 101, 37, 5)),
    "no_data": ((END, END + timedelta(days=10)), (0, 0, 0, 0)),
    "zero_length": ((at(40), at(40)), (0, 0, 0, 0)),
}
ORGS = ("A", "B", "C")
KINDS = ("calls", "audit")
each_period = pytest.mark.parametrize("name", PERIODS)
each_org = pytest.mark.parametrize("org", ORGS)
each_kind = pytest.mark.parametrize("kind", KINDS)


@pytest.fixture(scope="module")
def loaded():
    with ledger() as found:
        yield found


@pytest.fixture
def books(loaded):
    """어느 시험이든 조회 전후 격리 DB의 모든 테이블이 같아야 한다."""
    before = loaded.fingerprint()
    yield loaded
    assert loaded.fingerprint() == before


def count_of(name, org, kind):
    return (
        0 if org == "C" else PERIODS[name][1][ORGS.index(org) * 2 + (kind == "audit")]
    )


def truth(books, org, kind, period, chosen=lambda row: True):
    """기간·조건에 맞는 입력 행을 정렬한 목록 항목."""
    target = books.orgs[org]
    rows = target.calls if kind == "calls" else target.audits
    rows = [row for row in answers.within(rows, *period) if chosen(row)]
    if kind == "calls":
        return [call_item(row) for row in answers.order_calls(rows)]
    return [audit_item(row) for row in answers.order_audits(rows)]


def page_sizes(total, limit):
    full, rest = divmod(total, limit)
    return [limit] * full + ([rest] if rest or not full else [])


# G1 --------------------------------------------------------------------------


def test_g1_input_table_covers_every_required_shape():
    table = call_table((UUID(int=1), UUID(int=2)))
    assert Counter(row.group for row in table) == {
        "missing": 15,
        "zero": 5,
        "repriced": 36,
        "boundary": 45,
    }
    assert len({row.id for row in table}) == 101
    ties = Counter(INSTANTS)
    assert sorted(n for n in ties.values() if n > 1) == [3, 4, 4, 33]
    assert [at(p) for p in (28, 40, 89, 99)] == [at(p) for p in (31, 72, 92, 101)]
    assert MICRO in {a - b for a, b in zip(INSTANTS, INSTANTS[1:], strict=False)}
    assert START < at(101) and at(1) < END

    costs = {
        group: [answers.cost(row) for row in table if row.group == group]
        for group in ("missing", "zero", "repriced")
    }
    assert costs["missing"] == [None] * 15
    assert sorted(costs["zero"]) == [
        Decimal(text) for text in ("0", "0", "0.002", "0.002", "0.002")
    ]
    repriced = {}
    for row in table:
        if row.group == "repriced":
            key = row.model, row.tokens_in, row.tokens_out
            repriced.setdefault(key, set()).add(answers.cost(row))
    assert [len(found) for found in repriced.values()] == [3] * 12


def test_g1_rounding_answers_match_hand_calculation():
    """소수 9번째 자리 5의 바로 아래는 버리고, 정확히 5와 바로 위는 올린다."""
    table = call_table((UUID(int=1), UUID(int=2)))
    found = {}
    for row in table:
        if row.group == "boundary":
            found.setdefault((row.tokens_in, row.price_in), []).append(row)
    expected = {
        (1, "0.001"): ("0.00000000", "0.00000001", "0.00000001"),
        (7, "0.002"): ("0.00000001", "0.00000002", "0.00000002"),
        (2147483647, "0.15"): ("322.12254705", "322.12254706", "322.12254706"),
        (2147483647, "4"): ("8589.93458800", "8589.93458801", "8589.93458801"),
        (1000000, "9999"): ("9999.99999999", "10000.00000000", "10000.00000000"),
    }
    for (tokens, price), costs in expected.items():
        rows = sorted(found[tokens, Decimal(price)], key=lambda row: row.price_out)
        assert tuple(format(answers.cost(row), "f") for row in rows) == costs


def test_g1_input_table_exposes_wrong_calculations():
    table = call_table((UUID(int=1), UUID(int=2)))
    priced = [row for row in table if answers.cost(row) is not None]
    correct = answers.usage(table)["knownCostUsd"]
    with localcontext(prec=60):
        raw = [
            (r.tokens_in * r.price_in + r.tokens_out * r.price_out) / 1000000
            for r in priced
        ]
        truncated = sum(value.quantize(UNIT, ROUND_DOWN) for value in raw)
        bankers = sum(value.quantize(UNIT, ROUND_HALF_EVEN) for value in raw)
        rounded_late = sum(raw).quantize(UNIT)
    assert truncated != correct
    assert bankers != correct
    assert rounded_late != correct
    floating = [
        round(
            (r.tokens_in * float(r.price_in) + r.tokens_out * float(r.price_out)) / 1e6,
            8,
        )
        for r in priced
    ]
    wrong = [
        row
        for row, value in zip(priced, floating, strict=True)
        if Decimal(repr(value)) != answers.cost(row)
    ]
    assert wrong


@pytest.mark.parametrize(("org", "total"), [("A", 101), ("B", 37)])
def test_g1_stored_and_served_costs_equal_decimal_answers(books, org, total):
    expected = {row.id: answers.cost(row) for row in books.orgs[org].calls}
    assert len(expected) == total
    stored = books.stored_costs(org)
    assert stored == {
        uid: None if cost is None else format(cost, "f")
        for uid, cost in expected.items()
    }
    items, _ = books.walk(org, "calls", ALL, 100)
    served = {UUID(item["id"]): item["costUsd"] for item in items}
    assert served == expected


def test_g1_worker_keeps_price_of_each_call():
    """단가 A, 단가 B, 토큰 누락 순서로 실행한다. 뒤 실행이 앞 기록을 바꾸면 실패한다."""
    prices = [("2", "4", 500), ("3", "5", 500), ("3", "5", None)]
    providers = [
        CountingProvider(
            tokens_in=1000,
            tokens_out=out,
            price_in=Decimal(price_in),
            price_out=Decimal(price_out),
        )
        for price_in, price_out, out in prices
    ]
    worked = []
    history = run_worker(providers, worked.append)
    assert worked == [True, True, True, False]
    assert [provider.calls for provider in providers] == [1, 1, 1]

    added = []
    for before, after in zip(history, history[1:], strict=False):
        assert {uid: after[uid] for uid in before} == before
        added.append([row for uid, row in after.items() if uid not in before])
    assert [len(rows) for rows in added] == [1, 1, 1, 0]
    seen = [
        (row["tokens_in"], row["tokens_out"], row["price_in"], row["price_out"])
        for (row,) in added[:3]
    ]
    assert seen == [
        (1000, out, Decimal(price_in), Decimal(price_out))
        for price_in, price_out, out in prices
    ]
    assert [row["cost_usd"] for (row,) in added[:3]] == [
        Decimal("0.004"),
        Decimal("0.0055"),
        None,
    ]
    assert [row["result"] for (row,) in added[:3]] == ["OK"] * 3


# G2 --------------------------------------------------------------------------


@each_kind
@each_org
@each_period
@pytest.mark.parametrize("limit", [1, 30, 100])
def test_g2_pages_rebuild_the_exact_list(books, kind, org, name, limit):
    period = PERIODS[name][0]
    expected = truth(books, org, kind, period)
    assert len(expected) == count_of(name, org, kind)
    items, sizes = books.walk(org, kind, period, limit)
    assert items == expected
    assert sizes == page_sizes(len(expected), limit)


@each_kind
def test_g2_limit_may_change_between_pages(books, kind):
    items, sizes, after = [], [], {}
    for limit in (1, 30, 100):
        body = books.page("A", kind, ALL, limit=limit, **after)
        items += body["items"]
        sizes.append(len(body["items"]))
        after = {"cursor": body["nextCursor"]}
    assert sizes == [1, 30, 70]
    assert after == {"cursor": None}
    assert items == truth(books, "A", kind, ALL)


@pytest.mark.parametrize("limit", [1, 30, 100])
def test_g2_generation_filter_splits_calls_without_loss(books, limit):
    parts = []
    for generation in books.orgs["A"].generations:
        expected = truth(
            books, "A", "calls", ALL, lambda row, g=generation: row.generation == g
        )
        items, sizes = books.walk(
            "A", "calls", ALL, limit, generationId=str(generation)
        )
        assert items == expected
        assert sizes == page_sizes(len(expected), limit)
        total = books.read("A", "llm-usage", "usage", ALL, generationId=str(generation))
        assert total == answers.usage(books.orgs["A"].calls)
        parts.append(items)
    assert [len(part) for part in parts] == [68, 33]
    everything = truth(books, "A", "calls", ALL)
    assert sorted(item["id"] for part in parts for item in part) == sorted(
        item["id"] for item in everything
    )


@each_kind
def test_g2_cursor_is_refused_under_other_conditions(books, kind):
    path = {"calls": "llm-calls", "audit": "audit"}
    other = "audit" if kind == "calls" else "calls"
    cursor = books.page("A", kind, ALL, limit=30)["nextCursor"]
    assert cursor
    for org, target, period in (
        ("B", kind, ALL),
        ("A", kind, (START, at(1))),
        ("A", other, ALL),
    ):
        response = books.request(org, path[target], period, limit=30, cursor=cursor)
        assert_error(response, 422, "INVALID_CURSOR", "cursor")


# G3 --------------------------------------------------------------------------


@each_org
@each_period
def test_g3_totals_equal_answers_and_rebuilt_list(books, org, name):
    period = PERIODS[name][0]
    expected = answers.usage(answers.within(books.orgs[org].calls, *period))
    total = books.read(org, "llm-usage", "usage", period)
    assert total == expected
    assert total["calls"] == count_of(name, org, "calls")

    items, _ = books.walk(org, "calls", period, 30)
    known = [item["costUsd"] for item in items if item["costUsd"] is not None]
    assert total == {
        "calls": len(items),
        "knownCostUsd": sum(known, Decimal(0)),
        "unknownCostCount": len(items) - len(known),
    }
    summary = books.read(org, "audit/summary", "auditSummary", period)
    assert summary["records"] == count_of(name, org, "audit")


@each_kind
@each_org
@each_period
def test_g3_no_row_is_missing_or_repeated(books, kind, org, name):
    period = PERIODS[name][0]
    fields = ("id",) if kind == "calls" else ("reportId", "version")

    def keys(items):
        return Counter(tuple(item[field] for field in fields) for item in items)

    expected = keys(truth(books, org, kind, period))
    for limit in (30, 100):
        found = keys(books.walk(org, kind, period, limit)[0])
        assert expected - found == Counter()
        assert found - expected == Counter()
        assert [key for key, times in found.items() if times > 1] == []


@each_org
def test_g3_split_periods_add_up_to_the_whole(books, org):
    whole, before, after = (
        books.read(org, "llm-usage", "usage", PERIODS[name][0])
        for name in ("all", "before_split", "after_split")
    )
    assert {key: before[key] + after[key] for key in whole} == whole
    assert whole == answers.usage(books.orgs[org].calls)
