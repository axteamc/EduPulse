import threading
import time
from dataclasses import dataclass

import pytest
from tests.support.orgs import Event, Org, add_batch, make_org, rows, session
from tests.support.reports import add_recipient

# 요구사항 §4 손계산과 같은 배치: 관측 4명, 활동 1명, 공백 6·7·13·14일, 평균 30분.
EVENTS = [
    *session("U-1", "2025-02-17 09:00", "2025-02-17 09:20"),
    *session("U-1", "2025-02-17 13:00", "2025-02-17 13:40"),
    Event("U-2", "2025-02-16 10:00"),
    Event("U-3", "2025-02-10 10:00"),
    Event("U-4", "2025-02-09 10:00"),
]


@dataclass(frozen=True)
class Desk:
    """배치 하나와 기관 메일·Slack 수신처가 있는 기관."""

    org: Org
    batch: str
    mail: str
    slack: str


@pytest.fixture
def org():
    return make_org()


@pytest.fixture
def desk(org):
    return Desk(
        org,
        add_batch(org, EVENTS),
        add_recipient(org, "기관 메일"),
        add_recipient(org, "기관 Slack", channel="SLACK"),
    )


@pytest.fixture(autouse=True)
def idle_worker(request):
    """앞 시험이 접수한 작업의 처리가 no_effects에 이 시험의 쓰기로 보이지 않게 기다린다."""
    if "no_effects" not in request.fixturenames:
        return
    waiting = """SELECT (SELECT count(*) FROM batches WHERE state IN ('QUEUED','RUNNING'))
        + (SELECT count(*) FROM generations WHERE state IN ('QUEUED','RUNNING'))"""
    deadline = time.monotonic() + 20
    while rows(waiting) != [(0,)]:
        assert time.monotonic() < deadline, "워커가 남은 작업을 끝내지 못했다"
        threading.Event().wait(0.1)
