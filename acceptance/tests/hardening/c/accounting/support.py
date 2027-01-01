"""CQ2 입력표, 격리 DB 적재, 목록 이어 읽기. 정답은 answers가 입력표만 보고 만든다."""

import json
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import product
from random import Random
from uuid import UUID, uuid4

import pytest
from app import clock, db
from fastapi.testclient import TestClient
from main import app
from modules.generation.provider import MockLlmProvider
from modules.generation.worker import run_once
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from tests.support.state import NOW, seed, sha
from tests.hardening.c.accounting import answers
from tests.hardening.c.faults.support import isolated_database, libpq
from tests.support.effects import snapshot
from tests.support.http import assert_contract, auth

START = datetime(2025, 4, 1, tzinfo=UTC)
END = START + timedelta(days=90)
MICRO = timedelta(microseconds=1)
TOTAL = 101
# 정렬 위치(최신이 1)가 같은 시각을 쓰는 묶음. 30·60·90·100건 경계를 모두 가른다.
TIES = ((28, 31), (40, 72), (89, 92), (99, 101))
GAPS = (
    MICRO,
    timedelta(microseconds=999),
    timedelta(seconds=1),
    timedelta(hours=7, microseconds=1),
    timedelta(days=1),
)
SHARED = (*range(28, 32), *range(40, 73))
OTHER_AUDITS = (30, 31, 40, 41, 73)
MODELS = ("mock-a", "mock-b", "mock-c")
ENDPOINTS = {"calls": "llm-calls", "audit": "audit"}


@dataclass(frozen=True)
class Call:
    group: str
    tokens_in: int | None
    tokens_out: int | None
    price_in: Decimal | None
    price_out: Decimal | None
    model: str = MODELS[0]
    result: str = "OK"
    id: UUID = UUID(int=0)
    at: datetime = START
    generation: UUID = UUID(int=0)


@dataclass(frozen=True)
class Audit:
    report: UUID
    version: int
    at: datetime
    actor: UUID
    request: UUID
    reason: str


# 입력표 ---------------------------------------------------------------------


def _instants() -> list[datetime]:
    tied = {p for first, last in TIES for p in range(first + 1, last + 1)}
    moment, found, step = datetime(2025, 5, 10, 3, tzinfo=UTC), [], 0
    for position in range(1, TOTAL + 1):
        if position > 1 and position not in tied:
            moment -= GAPS[step % len(GAPS)]
            step += 1
        found.append(moment)
    return found


INSTANTS = _instants()


def at(position: int) -> datetime:
    return INSTANTS[position - 1]


def _missing() -> list[Call]:
    full = (1200, 340, Decimal("2.5"), Decimal("10"))
    results = ("STARTED", "ERROR", "TIMEOUT", "INVALID", "OK")
    masks = [mask for mask in product((True, False), repeat=4) if not all(mask)]
    return [
        Call(
            "missing",
            *(v if keep else None for v, keep in zip(full, mask, strict=True)),
            result=results[i % len(results)],
        )
        for i, mask in enumerate(masks)
    ]


def _zero() -> list[Call]:
    rows = (
        (0, 0, "2", "4"),
        (1000, 500, "0", "0"),
        (0, 500, "2", "4"),
        (1000, 0, "2", "4"),
        (1000, 500, "0", "4"),
    )
    return [Call("zero", i, o, Decimal(p), Decimal(q)) for i, o, p, q in rows]


def _repriced() -> list[Call]:
    versions = (("2", "4"), ("2.5", "10"), ("0.15", "0.6"))
    return [
        Call(
            "repriced",
            1000 + 137 * i,
            500 + 61 * i,
            Decimal(price_in),
            Decimal(price_out),
            model=MODELS[i % 3],
        )
        for i in range(12)
        for price_in, price_out in versions
    ]


# 토큰 입력, 단가 입력, 토큰×단가의 합. 합의 소수 셋째 자리 5가 비용의 소수 9번째 자리 5다.
HALVES = (
    (1, "0.001", "0.005"),
    (7, "0.002", "0.015"),
    (1, "0.01", "0.025"),
    (3, "0.1", "0.305"),
    (1000, "0.15", "150.005"),
    (1200, "0.25", "300.025"),
    (500, "3", "1500.015"),
    (8000, "0.5", "4000.045"),
    (65536, "0.125", "8192.005"),
    (123456, "1.1", "135801.605"),
    (999999, "0.3", "299999.705"),
    (1000000, "2", "2000000.005"),
    (2147483647, "0.15", "322122547.055"),
    (2147483647, "4", "8589934588.005"),
    (1000000, "9999", "9999999999.995"),
)


def _boundary() -> list[Call]:
    """출력 토큰 1개의 단가로 합을 맞춘다. 단가 최소 단위만큼 위아래로 움직인다."""
    return [
        Call(
            "boundary",
            tokens,
            1,
            Decimal(price),
            Decimal(target) - tokens * Decimal(price) + shift,
        )
        for tokens, price, target in HALVES
        for shift in (Decimal("-0.00000001"), Decimal(0), Decimal("0.00000001"))
    ]


def call_table(generations: tuple[UUID, UUID]) -> list[Call]:
    """값 묶음을 정렬 위치와 무관하게 섞어 시각·ID·생성 작업을 배정한다."""
    random = Random(20251)
    values = [*_missing(), *_zero(), *_repriced(), *_boundary()]
    random.shuffle(values)
    return [
        Call(
            **vars(value)
            | dict(
                id=UUID(int=random.getrandbits(128), version=4),
                at=moment,
                generation=generations[position % 3 == 0],
            )
        )
        for position, (value, moment) in enumerate(
            zip(values, INSTANTS, strict=True), 1
        )
    ]


def other_calls(generations: tuple[UUID, UUID]) -> list[Call]:
    """가 기관과 ID·시각이 같고 값만 다른 37건.

    여섯 건마다 0과 null이 섞인 호출, 부동소수로는 담지 못하는 18자리 단가를 하나씩 둔다.
    """
    table = call_table(generations)
    rows = []
    for i, position in enumerate(SHARED):
        tokens, price = 7000 + i, Decimal("1.23456789") * i
        if i % 6 == 0:
            tokens, price = 0, None
        elif i % 6 == 1:
            tokens, price = 1, Decimal("1234567890.12345678")
        rows.append(
            Call(
                "other",
                tokens,
                11 * i,
                price,
                Decimal("0.00000007") * i,
                id=table[position - 1].id,
                at=at(position),
                generation=generations[i % 2],
            )
        )
    return rows


def audit_table(reports: tuple[UUID, UUID], actor: UUID, positions) -> list[Audit]:
    """두 리포트를 번갈아 놓고 오래된 쪽부터 버전 5 이상을 매긴다."""
    versions, rows = [5, 5], []
    for position in sorted(positions, reverse=True):
        side = position % 2
        rows.append(
            Audit(
                reports[side],
                versions[side],
                at(position),
                actor,
                uuid4(),
                f"합성 사유 {position}",
            )
        )
        versions[side] += 1
    return rows


# 적재 -----------------------------------------------------------------------


@dataclass
class Org:
    name: str
    admin: UUID
    generations: tuple[UUID, UUID]
    reports: tuple[UUID, UUID]
    calls: list[Call]
    audits: list[Audit]
    headers: dict


def _seed_org(tx, name: str) -> Org:
    accounts = {role: uuid4() for role in ("R", "P", "M")}
    seed(tx, name, accounts, "DRAFT")
    rows = tx.execute(
        text("SELECT id, generation_id FROM reports WHERE org_id=:org ORDER BY id"),
        {"org": name},
    ).all()
    (first, one), (second, two) = rows
    return Org(name, accounts["M"], (one, two), (first, second), [], [], {})


def _load(tx, org: Org) -> None:
    random = Random(101)
    calls, audits = org.calls[:], org.audits[:]
    random.shuffle(calls)
    random.shuffle(audits)
    if calls:
        tx.execute(
            text("""INSERT INTO llm_call_logs
            (org_id,id,generation_id,request_id,provider,model,template_version,
             prompt_digest,safe_input,safe_output,tokens_in,tokens_out,price_in,price_out,
             started_at,latency_ms,result)
            VALUES (:org,:id,:generation,:id,'mock',:model,'v1',:digest,'합성 입력',
                    :output,:tokens_in,:tokens_out,:price_in,:price_out,:at,7,:result)"""),
            [
                vars(c) | dict(org=org.name, digest=sha(str(c.id)), output=_output(c))
                for c in calls
            ],
        )
    if audits:
        tx.execute(
            text("""INSERT INTO report_audit_logs
            (org_id,report_id,version,actor_id,action,before_status,after_status,
             reason,request_id,body_hash,recorded_at)
            VALUES (:org,:report,:version,:actor,'EDIT','DRAFT','DRAFT',
                    :reason,:request,:hash,:at)"""),
            [vars(a) | dict(org=org.name, hash=sha(a.reason)) for a in audits],
        )


def _output(call: Call) -> str | None:
    return "합성 출력" if call.result == "OK" else None


def call_item(call: Call) -> dict:
    """입력표 한 건이 목록에서 보여야 하는 모든 필드."""
    return dict(
        id=str(call.id),
        generationId=str(call.generation),
        analysisId=None,
        requestId=str(call.id),
        provider="mock",
        model=call.model,
        templateVersion="v1",
        safeInput="합성 입력",
        safeOutput=_output(call),
        purgedAt=None,
        tokensIn=call.tokens_in,
        tokensOut=call.tokens_out,
        priceIn=call.price_in,
        priceOut=call.price_out,
        costUsd=answers.cost(call),
        startedAt=call.at,
        latencyMs=7,
        result=call.result,
        errorCode=None,
    )


def audit_item(audit: Audit) -> dict:
    return dict(
        reportId=str(audit.report),
        version=audit.version,
        actorId=str(audit.actor),
        action="EDIT",
        beforeStatus="DRAFT",
        afterStatus="DRAFT",
        reason=audit.reason,
        recordedAt=audit.at,
        requestId=str(audit.request),
        bodyHash=sha(audit.reason),
    )


# 조회 -----------------------------------------------------------------------


@dataclass
class Ledger:
    url: str
    client: TestClient
    orgs: dict[str, Org]

    def request(self, org: str, path: str, period, **params):
        start, until = period
        query = {"from": start.isoformat(), "until": until.isoformat()} | params
        target = self.orgs[org]
        return self.client.get(
            f"/api/v1/orgs/{target.name}/{path}", params=query, headers=target.headers
        )

    def read(self, org: str, path: str, operation: str, period, **params) -> dict:
        """200 응답을 계약과 대조하고 금액은 원문 자릿수 그대로 Decimal로 읽는다."""
        response = self.request(org, path, period, **params)
        assert response.status_code == 200, response.text
        assert_contract(response, operation)
        return json.loads(response.text, parse_float=Decimal)

    def page(self, org: str, kind: str, period, **params) -> dict:
        body = self.read(org, ENDPOINTS[kind], kind, period, **params)
        stamp = "startedAt" if kind == "calls" else "recordedAt"
        for item in body["items"]:
            item[stamp] = datetime.fromisoformat(item[stamp])
        return body

    def walk(self, org: str, kind: str, period, limit: int, **params):
        """끝까지 이어 읽은 항목과 쪽별 건수. 커서가 돌기만 하면 실패한다."""
        items, sizes, after = [], [], {}
        while True:
            body = self.page(org, kind, period, limit=limit, **params, **after)
            items += body["items"]
            sizes.append(len(body["items"]))
            if body["nextCursor"] is None:
                return items, sizes
            assert len(sizes) <= TOTAL, "커서가 끝나지 않음"
            after = {"cursor": body["nextCursor"]}

    def stored_costs(self, org: str) -> dict[UUID, str | None]:
        engine = create_engine(self.url, poolclass=NullPool)
        with engine.connect() as tx:
            rows = tx.execute(
                text("""SELECT id, cost_usd::text FROM llm_call_logs
                        WHERE org_id=:org AND started_at >= :start"""),
                {"org": self.orgs[org].name, "start": START},
            ).all()
        return {uid: cost for uid, cost in rows}

    def fingerprint(self) -> dict:
        return snapshot(libpq(self.url))


@contextmanager
def ledger():
    """기관 셋을 적재한 격리 DB에 API를 연결한다. 가 101건, 나 37건, 다 0건."""
    with (
        isolated_database() as (owner_url, api_url),
        pytest.MonkeyPatch.context() as patch,
    ):
        patch.setattr(db, "engine", create_engine(api_url, poolclass=NullPool))
        with create_engine(owner_url, poolclass=NullPool).begin() as tx:
            orgs = {key: _seed_org(tx, f"CQ2-{key}") for key in ("A", "B", "C")}
            a, b = orgs["A"], orgs["B"]
            a.calls = call_table(a.generations)
            a.audits = audit_table(a.reports, a.admin, range(1, TOTAL + 1))
            b.calls = other_calls(b.generations)
            b.audits = audit_table(b.reports, b.admin, OTHER_AUDITS)
            for org in orgs.values():
                _load(tx, org)
        with TestClient(app) as client:
            for org in orgs.values():
                org.headers = auth(client, str(org.admin))
            yield Ledger(owner_url, client, orgs)


# 실제 생성 워커 ---------------------------------------------------------------


class CountingProvider(MockLlmProvider):
    calls = 0

    def generate(self, *args, **kwargs):
        self.calls += 1
        return super().generate(*args, **kwargs)


def run_worker(providers: list[CountingProvider], each: Callable) -> list[dict]:
    """대기 작업을 제공자 수만큼 넣고 run_once를 차례로 부른다. 매번 뒤의 호출 기록 전체를 모은다."""
    history = []
    with (
        isolated_database() as (owner_url, worker_url),
        pytest.MonkeyPatch.context() as patch,
    ):
        owner = create_engine(owner_url, poolclass=NullPool)
        frozen = clock.FixedClock(NOW)
        patch.setattr(clock, "CLOCK", frozen)
        patch.setattr(db, "engine", create_engine(worker_url, poolclass=NullPool))
        with owner.begin() as tx:
            source = _seed_org(tx, "CQ2-W").generations[0]
            for order in range(len(providers)):
                tx.execute(
                    text("""INSERT INTO generations
                    (org_id,kind,id,batch_id,creator_id,week_start,course_id,recipient_id,
                     recipient_version,facts,metric_version,state,created_at)
                    SELECT org_id, kind,:id,batch_id,creator_id,week_start,course_id,recipient_id,
                           recipient_version,facts,metric_version,'QUEUED',:at
                    FROM generations WHERE id=:source"""),
                    dict(id=uuid4(), at=NOW + order * MICRO, source=source),
                )
        for provider in [None, *providers, CountingProvider()]:
            if provider is not None:
                frozen.advance(seconds=1)
                each(run_once(provider=provider, publisher=lambda tx, job, body: None))
            with owner.connect() as tx:
                rows = tx.execute(text("SELECT * FROM llm_call_logs")).mappings()
                history.append({row["id"]: dict(row) for row in rows})
    return history
