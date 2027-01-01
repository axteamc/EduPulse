"""한 배치에 상태가 다른 강의를 여러 개 넣는 합성 기관. 서버와 화면 시험이 함께 쓴다."""

from datetime import datetime, timedelta, timezone
from itertools import count
from uuid import uuid4

import psycopg

from tests.support.effects import OWNER_DB
from tests.support.orgs import COPY_ACCOUNT, make_org

KST = timezone(timedelta(hours=9))
DAY = timedelta(days=1)
WEEK = "2025-02-24"
UNTIL = datetime(2025, 3, 3, tzinfo=KST)
OLD = UNTIL - 20 * DAY


def put(cur, table, rows):
    if rows:
        marks = ",".join(["%s"] * len(rows[0]))
        cur.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)


class School:
    """강의를 상태 이름으로 더한 뒤 save()로 배치 하나에 저장한다."""

    def __init__(self, org=None):
        self.org = org or make_org()
        self.batch = str(uuid4())
        self.serial = count(1)
        self.courses, self.lessons = [], []
        self.events, self.links, self.questions = [], [], []
        self.enrollments = []

    def event(self, user, course, at, name="video_start", lesson=None):
        key = f"E{next(self.serial):06}"
        self.events.append((key, at, name, user, course))
        if lesson:
            self.links.append((key, f"{course}-L{lesson}"))

    def crowd(self, course, lesson, total, stuck, at=OLD):
        """total명이 차시를 듣고 stuck명을 뺀 나머지는 바로 수료한다."""
        users = [f"{course}-u{next(self.serial)}" for _ in range(total)]
        for n, user in enumerate(users):
            self.event(user, course, at, lesson=lesson)
            if n >= stuck:
                self.event(user, course, at + DAY, "course_complete")
        return users

    def course(self, key, state, title=None):
        """state가 나오도록 만든 강의. SELECTED는 첫 차시가 선별된다."""
        if state != "NO_LESSON_INFO":
            self.courses.append((key, title or f"{key} 강의"))
            self.lessons += [(f"{key}-L{n}", key, n, f"차시 {n}") for n in (1, 2, 3)]
        if state == "SELECTED":
            users = self.crowd(key, 1, 25, 25)
            self.crowd(key, 2, 40, 0)
            self.questions += [
                (f"Q{next(self.serial):06}", user, key, f"{key}-L1", OLD)
                for user in users[:4]
            ]
        elif state == "NONE_SELECTED":
            self.crowd(key, 1, 30, 3)
            self.crowd(key, 2, 30, 3)
        elif state == "SMALL_SAMPLE":
            self.crowd(key, 1, 19, 19)
        elif state == "SHORT_OBSERVATION":
            for n in range(30):
                self.event(f"{key}-s{n}", key, UNTIL - DAY, lesson=1)
        elif state == "NO_LESSON_INFO":
            for n in range(3):
                self.event(f"{key}-p{n}", key, UNTIL - DAY)
        else:
            assert state == "NO_DATA", state
        return self

    def save(
        self,
        source="SIMULATED",
        start="2025-01-06",
        until="2025-03-03",
        state="SUCCEEDED",
        created="2025-03-03 09:00+09",
    ):
        key = (self.org.id, self.batch)
        with psycopg.connect(OWNER_DB) as db, db.cursor() as cur:
            cur.execute(
                """INSERT INTO batches (org_id,id,creator_id,file_hash,date_from,
                date_until,unit,rule_version,state,error_code,created_at,finished_at,
                source) VALUES (%s,%s,%s,%s,%s,%s,'PERCENT','v2',%s,%s,%s,%s,%s)""",
                (
                    *(*key, self.org.creator, uuid4().hex * 2, start, until, state),
                    "INTERNAL" if state == "FAILED" else None,
                    created,
                    created if state in ("SUCCEEDED", "FAILED") else None,
                    source,
                ),
            )
            put(cur, "course_catalog", [
                (*key, c, "1", title) for c, title in self.courses
            ])  # fmt: skip
            put(cur, "lessons", [
                (*key, *row, "THEORY", "목표") for row in self.lessons
            ])  # fmt: skip
            put(cur, "import_rows", [
                (*key, n, "ACCEPTED", "0" * 64)
                for n in range(1, len(self.events) + 1)
            ])  # fmt: skip
            put(cur, "events (org_id,batch_id,event_id,row_no,event_time,event_name,"
                "user_id,course_id,progress_rate,eligible)", [
                (*key, e, n, at, name, user, course, 10, True)
                for n, (e, at, name, user, course) in enumerate(self.events, 1)
            ])  # fmt: skip
            put(cur, "event_lessons", [(*key, *r) for r in self.links])
            put(cur, "questions", [
                (*key, *row, "생성자는 언제 불리나요?") for row in self.questions
            ])  # fmt: skip
            put(cur, "enrollments", [(*key, *r) for r in self.enrollments])
        return self


def add_teacher(org, *courses):
    """배정 강의만 있는 교육자의 로그인 이름."""
    account = str(uuid4())
    name = f"t-{account[:8]}"
    with psycopg.connect(OWNER_DB) as db:
        db.execute(COPY_ACCOUNT, (account, org.id, f"{name}@example.test", "REQUESTER"))
        for course in courses:
            db.execute(
                "INSERT INTO course_assignments VALUES (%s,%s,%s,%s,'2020-01-01',NULL)",
                (org.id, str(uuid4()), account, course),
            )
    return name
