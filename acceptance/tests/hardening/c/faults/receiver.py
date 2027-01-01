"""CQ1 영속 모의 수신기. 업무 DB와 별개인 SQLite 파일에 접수를 한 건씩 커밋한다.

중복을 일부러 제거하지 않는다. 같은 발송이 두 번 오면 두 행이 남아야 시험이 잡는다.
"""

import sqlite3
from contextlib import closing
from pathlib import Path

FIELDS = ("deliveryId", "channel", "targetRef", "approvalHash")


def create(path: Path | str) -> None:
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            """CREATE TABLE receipts(no INTEGER PRIMARY KEY AUTOINCREMENT,
               deliveryId TEXT, channel TEXT, targetRef TEXT, approvalHash TEXT)"""
        )


def accept(path: Path | str, wire: dict[str, str]) -> str:
    """접수 한 행을 커밋한 뒤 접수 번호를 돌려준다."""
    with closing(sqlite3.connect(path)) as db, db:
        cursor = db.execute(
            "INSERT INTO receipts(deliveryId,channel,targetRef,approvalHash)"
            " VALUES (?,?,?,?)",
            [wire[name] for name in FIELDS],
        )
        return f"receipt-{cursor.lastrowid}"


def receipts(path: Path | str, delivery_id: str) -> list[dict[str, str]]:
    with closing(sqlite3.connect(path)) as db:
        rows = db.execute(
            "SELECT 'receipt-' || no, deliveryId, channel, targetRef, approvalHash"
            " FROM receipts WHERE deliveryId=? ORDER BY no",
            [delivery_id],
        )
        return [dict(zip(("ref", *FIELDS), row, strict=True)) for row in rows]


def total(path: Path | str) -> int:
    with closing(sqlite3.connect(path)) as db:
        return db.execute("SELECT count(*) FROM receipts").fetchone()[0]
