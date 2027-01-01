"""C1.2 시험 격리: 전체 회귀 실행 시 이전 Step이 남긴 발송 큐 행을 비운다."""

import pytest
from sqlalchemy import create_engine, text

OWNER_URL = "postgresql+psycopg://postgres:local-owner-only@db/edupulse_d0"


@pytest.fixture(autouse=True)
def _isolate_delivery_queue():
    eng = create_engine(OWNER_URL, pool_pre_ping=True)
    try:
        with eng.begin() as db:
            db.execute(text("DELETE FROM delivery_attempts"))
            db.execute(text("DELETE FROM deliveries"))
        yield
    finally:
        eng.dispose()
