"""관문: 결과가 OK가 아닌데 비용을 아는 호출, 조회 조건을 바꾼 커서, 감사 리포트 필터, 값이 겹치지 않는 열."""

import json
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from tests.hardening.c.accounting import answers
from tests.hardening.c.accounting.support import (
    END,
    START,
    Call,
    CountingProvider,
    _load,
    at,
    audit_item,
    call_item,
    ledger,
    run_worker,
)
from tests.support.http import assert_error

ALL = (START, END)
APART = (START - timedelta(days=10), START - timedelta(days=9))
RESULTS = ("STARTED", "ERROR", "TIMEOUT", "INVALID", "OK")


@pytest.fixture(scope="module")
def books():
    """기관 다에 결과마다 비용이 다른 호출을 한 건씩 넣는다."""
    with ledger() as found:
        org = found.orgs["C"]
        org.calls = [
            Call(
                "failed",
                1000 * 10**i,
                0,
                Decimal("1"),
                Decimal("1"),
                result=result,
                id=UUID(int=i + 1, version=4),
                at=at(40),
                generation=org.generations[i % 2],
            )
            for i, result in enumerate(RESULTS)
        ]
        with create_engine(found.url, poolclass=NullPool).begin() as tx:
            _load(tx, org)
        yield found


def test_gate_failed_calls_keep_their_known_cost(books):
    calls = books.orgs["C"].calls
    items, _ = books.walk("C", "calls", ALL, 1)
    assert items == [call_item(call) for call in answers.order_calls(calls)]
    assert books.read("C", "llm-usage", "usage", ALL) == {
        "calls": 5,
        "knownCostUsd": Decimal("11.111"),
        "unknownCostCount": 0,
    }


class InvalidAnswer(CountingProvider):
    def generate(self, *args, **kwargs):
        answer = super().generate(*args, **kwargs)
        return replace(answer, payload={"summary": "형식 위반"})


def test_gate_worker_records_cost_of_rejected_answer():
    provider = InvalidAnswer(
        tokens_in=1000, tokens_out=500, price_in=Decimal("2"), price_out=Decimal("4")
    )
    before, after, _ = run_worker([provider], lambda worked: None)
    (row,) = [row for uid, row in after.items() if uid not in before]
    assert (row["result"], row["cost_usd"]) == ("INVALID", Decimal("0.004"))


@pytest.mark.parametrize("limit", [1, 30, 100])
def test_gate_report_filter_splits_audit_without_loss(books, limit):
    sizes = []
    for report in books.orgs["A"].reports:
        chosen = [row for row in books.orgs["A"].audits if row.report == report]
        items, _ = books.walk("A", "audit", ALL, limit, reportId=str(report))
        assert items == [audit_item(row) for row in answers.order_audits(chosen)]
        total = books.read(
            "A", "audit/summary", "auditSummary", ALL, reportId=str(report)
        )
        assert total["records"] == len(chosen)
        sizes.append(len(chosen))
    assert sizes == [50, 51]


def test_gate_cursor_is_bound_to_filter(books):
    org = books.orgs["A"]
    before = books.fingerprint()
    for kind, path, name, ids in (
        ("calls", "llm-calls", "generationId", org.generations),
        ("audit", "audit", "reportId", org.reports),
    ):
        first, second = map(str, ids)
        cursor = books.page("A", kind, ALL, limit=1, **{name: first})["nextCursor"]
        assert cursor
        for params in ({}, {name: second}):
            response = books.request("A", path, ALL, limit=1, cursor=cursor, **params)
            assert_error(response, 422, "INVALID_CURSOR", "cursor")
    assert books.fingerprint() == before


def test_gate_times_are_served_in_utc_z(books):
    for path, stamp in (("llm-calls", "startedAt"), ("audit", "recordedAt")):
        response = books.request("A", path, ALL, limit=100)
        stamps = [item[stamp] for item in json.loads(response.text)["items"]]
        assert len(stamps) == 100
        assert {value[-1] for value in stamps} == {"Z"}


def test_gate_similar_columns_are_not_swapped(books):
    """입력표는 요청 ID가 호출 ID와 같고 감사의 앞뒤 상태가 같아 열이 바뀌어도 모른다."""
    org = books.orgs["C"]
    row = dict(
        org=org.name,
        id=UUID(int=101, version=4),
        request=UUID(int=102, version=4),
        generation=org.generations[0],
        report=org.reports[0],
        actor=org.admin,
        at=APART[0],
    )
    with create_engine(books.url, poolclass=NullPool).begin() as tx:
        tx.execute(
            text("""INSERT INTO llm_call_logs
            (org_id,id,generation_id,request_id,provider,model,template_version,
             prompt_digest,safe_input,started_at,latency_ms,result,error_code)
            VALUES (:org,:id,:generation,:request,'p','m','t',repeat('b',64),
                    '합성 입력',:at,42,'TIMEOUT','MODEL_TIMEOUT')"""),
            row,
        )
        tx.execute(
            text("""INSERT INTO report_audit_logs
            (org_id,report_id,version,actor_id,action,before_status,after_status,
             request_id,body_hash,recorded_at)
            VALUES (:org,:report,9,:actor,'SUBMIT','DRAFT','PENDING',
                    :request,repeat('c',64),:at)"""),
            row,
        )
    (call,) = books.page("C", "calls", APART)["items"]
    assert (call["id"], call["requestId"]) == (str(row["id"]), str(row["request"]))
    assert (call["provider"], call["model"], call["templateVersion"]) == ("p", "m", "t")
    assert (call["latencyMs"], call["errorCode"]) == (42, "MODEL_TIMEOUT")
    (audit,) = books.page("C", "audit", APART)["items"]
    assert (audit["beforeStatus"], audit["afterStatus"]) == ("DRAFT", "PENDING")
    assert (audit["action"], audit["requestId"]) == ("SUBMIT", str(row["request"]))
