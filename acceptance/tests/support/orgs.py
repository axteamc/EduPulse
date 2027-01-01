"""화면 시험용 합성 기관·계정·배치. 시험마다 새 기관을 만들어 서로 영향을 주지 않는다."""

from dataclasses import dataclass
from datetime import datetime
from uuid import uuid4

import psycopg

from tests.support.effects import OWNER_DB

PASSWORD = "local-demo"
# 시드 계정과 같은 해시(local-demo).
COPY_ACCOUNT = """INSERT INTO accounts (id, org_id, email, password_hash, role, active)
SELECT %s, %s, %s, password_hash, %s, true FROM accounts WHERE email='r1@example.test'"""

# 기관 전체 배정(보고 담당)
ASSIGN_ORG = """INSERT INTO course_assignments (org_id, id, account_id, start_on)
VALUES (%s, %s, %s, '2020-01-01')"""


@dataclass(frozen=True)
class Org:
    id: str
    requester: str
    approver: str
    creator: str


def make_org() -> Org:
    org = "T" + uuid4().hex[:10]
    creator = str(uuid4())
    people = [(creator, "r", "REQUESTER"), (str(uuid4()), "p", "APPROVER")]
    with psycopg.connect(OWNER_DB) as db:
        db.execute("INSERT INTO organizations VALUES (%s, %s)", (org, org))
        for account, letter, role in people:
            mail = f"{letter}-{org.lower()}@example.test"
            db.execute(COPY_ACCOUNT, (account, org, mail, role))
        db.execute(ASSIGN_ORG, (org, str(uuid4()), creator))
    return Org(org, f"r-{org.lower()}", f"p-{org.lower()}", creator)


@dataclass(frozen=True)
class Event:
    """채택된 이벤트 한 행. at은 KST 시각 'YYYY-MM-DD HH:MM'이다."""

    user: str
    at: str
    name: str = "lesson_start"
    course: str | None = "K1"
    rate: int | None = None
    session: str | None = None


def session(user: str, start: str, end: str | None) -> list[Event]:
    key = "S-" + uuid4().hex[:8]
    rows = [Event(user, start, "login", None, None, key)]
    if end:
        rows.append(Event(user, end, "logout", None, None, key))
    return rows


def add_batch(
    org: Org,
    events: list[Event] = (),
    *,
    start: str = "2025-01-01",
    until: str = "2025-02-24",
    state: str = "SUCCEEDED",
    created: str = "2025-03-03 09:00",
    error: str | None = None,
    quarantined: list[tuple[str, str, list[int]]] = (),
    warnings: list[tuple[int, str, str, list[int]]] = (),
) -> str:
    """배치와 그 행을 직접 저장한다. 격리 행은 이벤트 뒤 번호를 차례로 쓴다."""
    batch = str(uuid4())
    with psycopg.connect(OWNER_DB) as db, db.cursor() as cur:
        cur.execute("SET TIME ZONE 'Asia/Seoul'")
        cur.execute(
            """INSERT INTO batches (org_id,id,creator_id,file_hash,date_from,date_until,
            unit,rule_version,state,error_code,created_at,finished_at)
            VALUES (%s,%s,%s,%s,%s,%s,'PERCENT','v1',%s,%s,%s,%s)""",
            (
                *(org.id, batch, org.creator, uuid4().hex * 2, start, until),
                *(state, error, created),
                created if state in ("SUCCEEDED", "FAILED") else None,
            ),
        )
        total = len(events) + len(quarantined)
        cur.executemany(
            "INSERT INTO import_rows VALUES (%s,%s,%s,%s,%s)",
            [
                (
                    *(org.id, batch, n),
                    "ACCEPTED" if n <= len(events) else "QUARANTINED",
                    "0" * 64,
                )
                for n in range(1, total + 1)
            ],
        )
        cur.executemany(
            """INSERT INTO events (org_id,batch_id,event_id,row_no,event_time,event_name,
            user_id,course_id,progress_rate,session_id,device_type,eligible)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'pc',true)""",
            [
                (
                    *(org.id, batch, f"E{n:05}", n),
                    datetime.fromisoformat(e.at + "+09:00"),
                    *(e.name, e.user, e.course, e.rate, e.session),
                )
                for n, e in enumerate(events, 1)
            ],
        )
        logs = [
            (len(events) + n, *issue) for n, issue in enumerate(quarantined, 1)
        ] + list(warnings)
        cur.executemany(
            "INSERT INTO data_quality_logs VALUES (%s,%s,%s,%s,%s,%s)",
            [(org.id, batch, *log) for log in logs],
        )
    return batch


def rows(query: str, *args) -> list[tuple]:
    with psycopg.connect(OWNER_DB) as db:
        return db.execute(query, args).fetchall()
