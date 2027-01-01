"""운영 중인 시연판 DB를 지금 버전으로 올린다. 있는 자료는 지우지 않는다.

    uv run --no-project --with 'psycopg[binary]' --with argon2-cffi \
        python tools/cloudrun/update_db.py .env [--apply]

.env의 DB_URL은 소유자 접속 주소다. 빠진 이행만 차례로 적용하고, 새 표의 권한과 체험에 쓸
가상 학습자의 받는 곳을 넣는다. 모두 한 트랜잭션이고 --apply가 없으면 확인만 하고 되돌린다.
여러 번 실행해도 결과가 같다. 이미 있는 계정에는 강의 배정을 만들지 않는다.

005를 처음 적용하면 꺼져 있던 계정은 모두 정지가 된다. 가입 신청이었던 계정은 운영자가 하나씩
확인해 pending=true로 표시한다.
"""

from pathlib import Path
import sys

import psycopg
from psycopg import sql

from init_db import (
    BULK,
    ROLE,
    body,
    close_public,
    open_bulk,
    owner_url,
    signup_access,
)

MIGRATIONS = (
    ("contracts/migrations/002_learning_context.sql", "course_assignments", None),
    ("contracts/migrations/003_report_kind.sql", "question_analyses", None),
    ("contracts/migrations/004_learner_support.sql", "recipients", "account_id"),
    ("contracts/migrations/005_account_pending.sql", "accounts", "pending"),
)
# 시뮬레이터가 만드는 학습자 번호. demo.json의 기관당 인원보다 넉넉하게 둔다.
LEARNERS = 600

LEARNER_MAIL = """INSERT INTO recipients
 (org_id,id,user_id,channel,masked_label,secret_ref,version,active,consent_at)
 SELECT o, md5(o || '-learner-' || n)::uuid, o || '-U' || lpad(n::text,5,'0'), 'EMAIL',
  '학습자 ' || n || '번 이메일', 'mock/' || o || '/learner/' || n, 1, true, '2025-03-02T15:00Z'
 FROM unnest(ARRAY['O1','O2']) o CROSS JOIN generate_series(1,%s) n
 ON CONFLICT DO NOTHING"""

LABELS = """UPDATE recipients SET masked_label=CASE masked_label
  WHEN 'group' THEN '기관 담당자 이메일' WHEN 'slack' THEN '교육팀 슬랙'
  ELSE '예전 학습자 이메일' END
 WHERE masked_label IN ('group','slack','personal')"""


def missing(db, table, column):
    return not db.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_schema='public'"
        " AND table_name=%s AND (%s::text IS NULL OR column_name=%s::text)",
        (table, column, column),
    ).fetchone()


def update(db):
    for name, table, column in MIGRATIONS:
        if missing(db, table, column):
            db.execute(body(name))
            print("적용", Path(name).name)
    db.execute(
        "\n".join(
            x
            for x in body("server/db/integration/access.sql").splitlines()
            if "CREATE ROLE" not in x
        )
    )
    role = sql.Identifier(ROLE)
    if not db.execute(
        "SELECT to_regprocedure('ingest_private.analyze_events()')"
    ).fetchone()[0]:
        db.execute(body("contracts/migrations/006_ingest_stats.sql"))
        print("적용", "006_ingest_stats.sql")
    rows = db.execute(
        "SELECT tablename FROM pg_tables t WHERE schemaname='public' AND NOT EXISTS"
        " (SELECT 1 FROM pg_policies p WHERE p.schemaname='public'"
        " AND p.tablename=t.tablename) AND NOT tablename = ANY(%s)",
        (list(BULK),),
    ).fetchall()
    for (name,) in rows:
        table = sql.Identifier(name)
        db.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        db.execute(
            sql.SQL(
                "CREATE POLICY app_all ON {} TO {} USING (true) WITH CHECK (true)"
            ).format(table, role)
        )
    print("행 수준 보안을 새로 켠 표", len(rows))
    # 새로 켠 표에 붙은 열린 정책과 정지한 계정까지 열어 두던 옛 정책을 걷어 낸다.
    db.execute(signup_access.GRANT)
    open_bulk(db)
    close_public(db)
    print("가상 학습자 받는 곳", db.execute(LEARNER_MAIL, (LEARNERS,)).rowcount)
    db.execute(LABELS)
    db.execute(
        "UPDATE organizations SET name=CASE id WHEN 'O1' THEN '연습 교육원 1'"
        " ELSE '연습 교육원 2' END WHERE id IN ('O1','O2') AND name IN ('One','Two')"
    )


def main(env, *flags):
    if flags not in ((), ("--apply",)):
        raise SystemExit("알 수 없는 옵션")
    with psycopg.connect(owner_url(Path(env)), connect_timeout=15) as db:
        db.execute("SET LOCAL lock_timeout='10s'")
        update(db)
        if not flags:
            db.rollback()
            print("확인만 했고 모두 되돌렸다")
            return
    print("완료")


if __name__ == "__main__":
    main(*sys.argv[1:])
