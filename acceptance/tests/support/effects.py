"""서버와 화면 시험에서 거절 요청 전후의 DB·감사·외부 호출 원장을 비교한다."""

from contextlib import contextmanager

import psycopg
from psycopg import sql

OWNER_DB = "postgresql://postgres:local-owner-only@db/edupulse_d0"
# 외부 호출은 보내기 전에 이 두 원장에 먼저 기록한다(생성 STARTED, 발송 SENDING).
LEDGERS = {"report_audit_logs", "llm_call_logs", "delivery_attempts"}


def snapshot(url=OWNER_DB):
    """모든 테이블의 행 수와 내용 지문.

    행마다 만든 64비트 해시를 더한다. 행 순서와 무관하고 한 행이라도 바뀌면 달라진다.
    전체 행을 문자열로 이어 정렬하면 행이 쌓일수록 시험 시간의 대부분을 쓴다.
    """
    with psycopg.connect(url) as db:
        names = [
            name
            for (name,) in db.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname='public'"
            )
        ]
        assert LEDGERS <= set(names)
        # 한 문장으로 읽어 모든 테이블을 같은 시점에서 본다.
        query = sql.SQL(" UNION ALL ").join(
            sql.SQL(
                "SELECT {}, count(*), sum(hashtextextended(t::text, 0))::text FROM {} t"
            ).format(sql.Literal(name), sql.Identifier(name))
            for name in names
        )
        return {name: (count, mark) for name, count, mark in db.execute(query)}


@contextmanager
def unchanged_database():
    before = snapshot()
    yield
    assert snapshot() == before
