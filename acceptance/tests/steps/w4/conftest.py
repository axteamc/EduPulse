import threading
import time

import pytest
from tests.steps.w3.conftest import desk as desk
from tests.steps.w3.conftest import org as org
from tests.support.orgs import rows


@pytest.fixture(autouse=True)
def idle_worker(request):
    """앞 시험이 접수한 작업의 처리가 no_effects에 이 시험의 쓰기로 보이지 않게 기다린다."""
    if "no_effects" not in request.fixturenames:
        return
    waiting = """SELECT (SELECT count(*) FROM batches WHERE state IN ('QUEUED','RUNNING'))
        + (SELECT count(*) FROM generations WHERE state IN ('QUEUED','RUNNING'))
        + (SELECT count(*) FROM deliveries WHERE state IN ('QUEUED','SENDING'))"""
    deadline = time.monotonic() + 20
    while rows(waiting) != [(0,)]:
        assert time.monotonic() < deadline, "워커가 남은 작업을 끝내지 못했다"
        threading.Event().wait(0.1)
