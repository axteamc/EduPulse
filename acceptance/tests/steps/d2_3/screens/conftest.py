import threading
import time

import pytest
from tests.support.orgs import make_org, rows


@pytest.fixture
def org():
    return make_org()


@pytest.fixture(autouse=True)
def idle_worker(request):
    """앞 시험이 접수한 배치의 처리가 no_effects에 이 시험의 쓰기로 보이지 않게 기다린다."""
    if "no_effects" not in request.fixturenames:
        return
    waiting = "SELECT count(*) FROM batches WHERE state IN ('QUEUED', 'RUNNING')"
    deadline = time.monotonic() + 20
    while rows(waiting) != [(0,)]:
        assert time.monotonic() < deadline, "워커가 남은 배치를 끝내지 못했다"
        threading.Event().wait(0.1)
