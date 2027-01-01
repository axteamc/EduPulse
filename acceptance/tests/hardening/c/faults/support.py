"""CQ1 격리 DB, 워커 자식 프로세스 제어, 지점별 전체 흐름. 관찰만 모으고 판정은 시험이 한다."""

import json
import os
import select
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from app import clock, db
from app.settings import settings
from fastapi.testclient import TestClient
from httpx import Response
from main import app
from modules.delivery import adapters
from modules.delivery import worker as delivery
from psycopg import sql
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

from tests.support.state import NOW, OWNER, ROLES, seed, snapshot
from tests.hardening.c.faults import receiver
from tests.support import effects
from tests.support.http import auth

ROUNDS = 3
WORKER = "cq1-worker"
TIMEOUT = 60
SCHEMA = Path("/app/contracts/schema.sql")
MIGRATIONS = tuple(
    SCHEMA.parent / "migrations" / name
    for name in (
        "002_learning_context.sql",
        "003_report_kind.sql",
        "004_learner_support.sql",
        "005_account_pending.sql",
    )
)
UNRECEIVED = ("claimed", "before_receipt")


@dataclass
class View:
    """한 발송의 DB 행 전체와 수신기 접수. API 응답은 따로 판정하므로 비교에서 뺀다."""

    db: dict
    receipts: list
    api: Response | None = field(compare=False)


@dataclass
class Work:
    org: str
    accounts: dict[str, UUID]
    report: UUID
    neighbor: UUID
    seeded: dict
    id: UUID
    evidence: list[str] = field(default_factory=list)
    reader: dict[str, str] = field(default_factory=dict)
    queued: View | None = None


@dataclass
class Run:
    """워커 자식 한 번의 실행. 멈춘 지점이 없으면 reached는 None이다."""

    reached: tuple[str, str] | None
    returncode: int
    stderr: str
    paused: View | None = None
    after: View | None = None
    locked: tuple[bool, bool] | None = None
    connections: tuple[int, int] | None = None


@dataclass
class Reply:
    name: str
    response: Response
    before: dict
    after: dict
    sends: int


class SendSpy:
    """API를 처리하는 부모 프로세스의 어댑터 호출 기록. 워커 자식과는 무관하다."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def send(self, payload: adapters.DeliveryPayload) -> adapters.AdapterResult:
        self.calls.append(str(payload.delivery_id))
        return adapters.AdapterResult("ACCEPTED", "unexpected-parent-send")


@dataclass
class Flow:
    stage: str
    works: list[Work] = field(default_factory=list)
    stops: list[Run] = field(default_factory=list)
    expiry_stop: Run | None = None
    second_stop: Run | None = None
    second_reconciled: Reply | None = None
    restarts: dict[str, Run] = field(default_factory=dict)
    views: dict[str, list[View]] = field(default_factory=dict)
    refused: list[Reply] = field(default_factory=list)
    reconciled: list[Reply] = field(default_factory=list)
    retried: list[tuple[int, Reply]] = field(default_factory=list)
    total_receipts: int = 0
    shared_before: dict = field(default_factory=dict)
    shared_after: dict = field(default_factory=dict)
    leftover_databases: list[str] = field(default_factory=list)

    @property
    def last(self) -> list[View]:
        return self.views["final"]


def in_database(url: str, name: str) -> str:
    return make_url(url).set(database=name).render_as_string(hide_password=False)


def libpq(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://")


@contextmanager
def isolated_database():
    """새 DB에 계약 DDL을 적용하고 원래 DB의 d0_api 권한을 그대로 옮긴다."""
    name = "cq1_" + uuid4().hex
    with psycopg.connect(effects.OWNER_DB, autocommit=True) as admin:
        grants = admin.execute(
            """SELECT table_name, privilege_type
               FROM information_schema.role_table_grants
               WHERE grantee='d0_api' AND table_schema='public'"""
        ).fetchall()
        assert grants
        database = sql.Identifier(name)
        admin.execute(sql.SQL("CREATE DATABASE {}").format(database))
        try:
            owner = in_database(OWNER, name)
            with psycopg.connect(libpq(owner), autocommit=True) as fresh:
                for ddl in (SCHEMA, *MIGRATIONS):
                    fresh.execute(ddl.read_text(encoding="utf-8"))
                for table, privilege in grants:
                    grant = sql.SQL("GRANT {} ON {} TO d0_api")
                    fresh.execute(
                        grant.format(sql.SQL(privilege), sql.Identifier(table))
                    )
            yield owner, in_database(settings().database_url, name)
        finally:
            drop = sql.SQL("DROP DATABASE {} WITH (FORCE)")
            admin.execute(drop.format(database))


def leftover_databases() -> list[str]:
    with psycopg.connect(effects.OWNER_DB) as admin:
        rows = admin.execute("SELECT datname FROM pg_database WHERE datname ~ '^cq1_'")
        return [name for (name,) in rows]


@dataclass
class Lab:
    owner_url: str
    worker_url: str
    receiver: Path
    owner: Engine
    client: TestClient
    spy: SendSpy

    def enqueue(self) -> Work:
        """새 기관의 승인본(버전 4) 하나를 send로 큐에 넣는다. 이웃 리포트는 넣지 않는다."""
        org, accounts = str(uuid4()), {name: uuid4() for name in ROLES}
        with self.owner.begin() as tx:
            report, version = seed(tx, org, accounts, "APPROVED")
        seeded = snapshot(self.owner, org, accounts["P"])
        (neighbor,) = (key for (key,) in seeded["reports"] if key != report)
        response = self.client.post(
            f"/api/v1/orgs/{org}/reports/{report}/send",
            headers=auth(self.client, accounts["P"], key=True),
            json={"version": version},
        )
        assert response.status_code == 202, response.text
        delivery = UUID(response.json()["deliveryId"])
        work = Work(org, accounts, report, neighbor, seeded, delivery)
        work.reader = auth(self.client, accounts["R"])
        work.queued = self.observe(work)
        return work

    def observe(self, work: Work) -> View:
        return View(
            db=snapshot(self.owner, work.org, work.accounts["P"]),
            receipts=receiver.receipts(self.receiver, str(work.id)),
            api=self.client.get(
                f"/api/v1/orgs/{work.org}/deliveries/{work.id}", headers=work.reader
            ),
        )

    def command(self, work: Work, name: str, actor: str, **body) -> Reply:
        url = f"/api/v1/orgs/{work.org}/deliveries/{work.id}"
        version = self.observe(work).db["reports"][work.report,]["version"]
        headers = auth(self.client, work.accounts[actor], key=True)
        before = effects.snapshot(libpq(self.owner_url))
        sent = len(self.spy.calls)
        response = self.client.post(
            f"{url}/{name}", headers=headers, json={"version": version, **body}
        )
        after = effects.snapshot(libpq(self.owner_url))
        return Reply(name, response, before, after, len(self.spy.calls) - sent)

    def retry(self, work: Work) -> Reply:
        return self.command(work, "retry", "P")

    def reconcile(self, work: Work) -> Reply:
        """관리자가 수신기 기록을 근거로 판정한다. 없으면 미접수 확인 번호를 남긴다."""
        found = receiver.receipts(self.receiver, str(work.id))
        if found:
            outcome, evidence = "ACCEPTED", found[0]["ref"]
        else:
            outcome, evidence = "FAILED", f"not-received-{len(work.evidence) + 1}"
            work.evidence.append(evidence)
        return self.command(
            work, "reconcile", "M", outcome=outcome, evidenceRef=evidence
        )

    def locked(self, work: Work) -> bool:
        query = text(
            "SELECT 1 FROM reports WHERE org_id=:org AND id=:id FOR UPDATE NOWAIT"
        )
        try:
            with self.owner.begin() as tx:
                tx.execute(query, {"org": work.org, "id": work.report})
        except OperationalError as exc:
            if getattr(exc.orig, "sqlstate", None) != "55P03":
                raise
            return True
        return False

    def connections(self) -> int:
        with self.owner.connect() as tx:
            return tx.scalar(
                text(
                    """SELECT count(*) FROM pg_stat_activity
                       WHERE datname=current_database() AND application_name=:name"""
                ),
                {"name": WORKER},
            )

    def disconnected(self) -> int:
        """서버가 끊긴 연결을 치울 때까지 잠깐 기다리고 남은 수를 돌려준다."""
        until = time.monotonic() + 10
        while (left := self.connections()) and time.monotonic() < until:
            time.sleep(0.05)
        return left

    def run(self, at: datetime, works: list[Work], stop: str | None = None) -> Run:
        """워커를 띄운다. 멈춤 신호가 오면 관찰하고 SIGKILL, 없으면 끝까지 기다린다."""
        command = [sys.executable, "-m", "tests.hardening.c.faults.worker_process"]
        command += ["--receiver", str(self.receiver), "--at", at.isoformat()]
        if stop:
            command += ["--stop", stop]
        env = os.environ | {"DATABASE_URL": self.worker_url, "PGAPPNAME": WORKER}
        with (
            tempfile.TemporaryFile("w+") as errors,
            subprocess.Popen(
                command, env=env, stdout=subprocess.PIPE, stderr=errors, text=True
            ) as child,
        ):
            try:
                ready, _, _ = select.select([child.stdout], [], [], TIMEOUT)
                line = child.stdout.readline() if ready else ""
                if not line:
                    # 신호 없이 출력이 닫혔으면 정상 종료를, 시간이 다 됐으면 강제 종료를 기록한다.
                    if ready:
                        child.wait(TIMEOUT)
                    else:
                        child.kill()
                        child.wait()
                    errors.seek(0)
                    return Run(None, child.returncode, errors.read())
                point, delivery = json.loads(line)
                work = next(w for w in works if str(w.id) == delivery)
                paused, locked = self.observe(work), self.locked(work)
                alive = self.connections()
                child.send_signal(signal.SIGKILL)
                child.wait(TIMEOUT)
                left = self.disconnected()
                errors.seek(0)
                return Run(
                    (point, delivery),
                    child.returncode,
                    errors.read(),
                    paused,
                    self.observe(work),
                    (locked, self.locked(work)),
                    (alive, left),
                )
            finally:
                if child.poll() is None:
                    child.kill()


@contextmanager
def laboratory():
    """부모의 API도 격리 DB와 고정 시계를 쓴다. 실패해도 DB·연결·임시 파일을 지운다."""
    with (
        tempfile.TemporaryDirectory() as folder,
        isolated_database() as (owner_url, worker_url),
        pytest.MonkeyPatch.context() as patch,
    ):
        path = Path(folder) / "receiver.db"
        receiver.create(path)
        owner = create_engine(owner_url, poolclass=NullPool)
        patch.setattr(db, "engine", create_engine(worker_url, poolclass=NullPool))
        spy = SendSpy()
        for module in (adapters, delivery):
            patch.setattr(
                module, "default_adapters", lambda: {"EMAIL": spy, "SLACK": spy}
            )
        with TestClient(app) as client:
            yield Lab(owner_url, worker_url, path, owner, client, spy), patch


def run_flow(stage: str) -> Flow:
    """한 지점의 장애 3회부터 복구·대사·재시도까지 한 번 실행한다."""
    flow = Flow(stage, shared_before=effects.snapshot())
    with laboratory() as (lab, patch):
        play(flow, lab, patch)
        flow.total_receipts = receiver.total(lab.receiver)
    flow.shared_after = effects.snapshot()
    flow.leftover_databases = leftover_databases()
    return flow


def play(flow: Flow, lab: Lab, patch: pytest.MonkeyPatch) -> None:
    works = flow.works

    def at(**delta) -> datetime:
        moment = NOW + timedelta(**delta)
        patch.setattr(clock, "CLOCK", clock.FixedClock(moment))
        return moment

    def look(label: str) -> None:
        flow.views[label] = [lab.observe(work) for work in works]

    def restart(label: str, **delta) -> None:
        flow.restarts[label] = lab.run(at(**delta), works)
        look(label)

    start = at()
    for _ in range(ROUNDS):
        works.append(lab.enqueue())
        flow.stops.append(lab.run(start, works, flow.stage))

    restart("59s", seconds=59)
    if flow.stage == "after_receipt":
        flow.expiry_stop = lab.run(at(seconds=60), works, "expiring")
        look("after_expiry_kill")
    restart("60s", seconds=60)
    restart("1h", hours=1)
    restart("1d", days=1)

    flow.refused += [lab.retry(work) for work in works]
    if flow.stage == "done":
        refused = [lab.reconcile(work) for work in works]
        flow.refused = [r for pair in zip(flow.refused, refused) for r in pair]
    else:
        flow.reconciled += [lab.reconcile(work) for work in works]
        look("reconciled")
    if flow.stage in UNRECEIVED:
        # 첫 회차는 두 번째 시도도 같은 지점에서 끊어 마지막 세 번째 시도까지 쓴다.
        first = works[0]
        flow.retried.append((0, lab.retry(first)))
        flow.second_stop = lab.run(at(days=1), works, flow.stage)
        restart("second_60s", days=1, seconds=60)
        restart("second_1h", days=1, hours=1)
        flow.second_reconciled = lab.reconcile(first)
        look("second_reconciled")
        flow.retried += [(index, lab.retry(work)) for index, work in enumerate(works)]
    restart("final", days=1, hours=1)
    restart("later", days=2)
