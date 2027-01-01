"""빈 Supabase DB에 스키마·합성 자료·앱 역할을 한 트랜잭션으로 넣는다.

    uv run --no-project --with 'psycopg[binary]' --with argon2-cffi \
        python tools/cloudrun/init_db.py .env <비밀값을 저장할 새 파일>

.env의 DB_URL은 소유자 접속 주소다. public에 테이블이 하나라도 있으면 시작하지 않는다.
앱 접속값과 계정별 새 비밀번호는 JSON 파일(본인만 읽기)에만 쓰고 출력하지 않는다.
"""

import json
import os
from pathlib import Path
import secrets
import sys
from urllib.parse import urlsplit

from argon2 import PasswordHasher
import psycopg
from psycopg import sql

APP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(APP / "server/app"))
import signup_access  # noqa: E402

ROLE = "d0_api"
# PostgreSQL은 행 수준 보안을 켠 표에 COPY로 넣지 못한다. 자료를 한꺼번에 넣는 이 표들은
# 보안을 끄고, 공개 API 역할의 권한을 회수한 것으로만 막는다.
BULK = (
    "import_rows",
    "data_quality_logs",
    "events",
    "course_catalog",
    "lessons",
    "concepts",
    "event_lessons",
    "quiz_results",
    "questions",
    "enrollments",
)


def body(name):
    """파일의 BEGIN·COMMIT·ROLLBACK 줄을 빼 바깥 트랜잭션 하나로 묶는다."""
    lines = (APP / name).read_text(encoding="utf-8").splitlines()
    ends = {"BEGIN;", "COMMIT;", "ROLLBACK;"}
    return "\n".join(x for x in lines if x.strip() not in ends)


def owner_url(path):
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("DB_URL="):
            return line.partition("=")[2].strip().strip("\"'")
    raise SystemExit("DB_URL이 없음")


def allow_app(db):
    """행 수준 보안은 켜 두고 앱 역할만 통과시킨다. 기관 조건은 앱이 건다.

    Supabase는 새 테이블의 행 수준 보안을 자동으로 켜서 정책이 없으면 0건이 보인다.
    """
    names = db.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")
    for (name,) in names.fetchall():
        table = sql.Identifier(name)
        db.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        db.execute(
            sql.SQL(
                "CREATE POLICY app_all ON {} TO {} USING (true) WITH CHECK (true)"
            ).format(table, sql.Identifier(ROLE))
        )


def open_bulk(db):
    for name in BULK:
        table = sql.Identifier(name)
        db.execute(sql.SQL("DROP POLICY IF EXISTS app_all ON {}").format(table))
        db.execute(sql.SQL("ALTER TABLE {} DISABLE ROW LEVEL SECURITY").format(table))


def close_public(db):
    """Supabase 공개 API가 쓰는 역할은 이 앱의 표를 볼 수 없다."""
    public = db.execute(
        "SELECT string_agg(quote_ident(rolname), ', ') FROM pg_roles"
        " WHERE rolname IN ('anon','authenticated','service_role')"
    ).fetchone()[0]
    if public:
        db.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {public}")
        db.execute(
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public"
            f" REVOKE ALL ON TABLES FROM {public}"
        )
    db.execute("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC")


def fill(db, password, accounts):
    db.execute(body("contracts/schema.sql"))
    # 제약 검사가 넣은 자료는 되돌린다.
    with db.transaction(force_rollback=True):
        db.execute(body("contracts/schema-check.sql"))
    db.execute(body("contracts/migrations/002_learning_context.sql"))
    db.execute(body("contracts/migrations/003_report_kind.sql"))
    db.execute(body("contracts/migrations/004_learner_support.sql"))
    db.execute(body("contracts/migrations/005_account_pending.sql"))
    db.execute(body("server/db/integration/seed.sql"))
    # 저장소에 적힌 로컬 비밀번호 대신 새 값으로 역할을 먼저 만든다.
    db.execute(
        sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
            sql.Identifier(ROLE), sql.Literal(password)
        )
    )
    grants = [
        x
        for x in body("server/db/integration/access.sql").splitlines()
        if "CREATE ROLE" not in x
    ]
    db.execute("\n".join(grants))
    db.execute(body("contracts/migrations/006_ingest_stats.sql"))
    hasher = PasswordHasher()
    for email, value in accounts.items():
        changed = db.execute(
            "UPDATE accounts SET password_hash=%s WHERE email=%s",
            (hasher.hash(value), email),
        )
        assert changed.rowcount == 1
    # 시험용 정지 계정은 시연에 쓰지 않는다.
    db.execute("DELETE FROM accounts WHERE NOT active")
    known = db.execute(
        "SELECT count(*) FROM accounts WHERE NOT email = ANY(%s)", (list(accounts),)
    ).fetchone()
    assert known == (0,)
    allow_app(db)
    db.execute(signup_access.GRANT)
    open_bulk(db)
    close_public(db)


def main(env, out):
    owner = owner_url(Path(env))
    parts = urlsplit(owner)
    ref = (parts.username or "").partition(".")[2]
    password = secrets.token_urlsafe(32)
    logins = ("r1", "p1", "r2", "p2", "admin")
    accounts = {f"{x}@example.test": secrets.token_urlsafe(12) for x in logins}
    user = f"{ROLE}.{ref}" if ref else ROLE
    saved = {
        "database_url": f"postgresql+psycopg://{user}:{password}"
        f"@{parts.hostname}:{parts.port}{parts.path}?sslmode=require",
        "cursor_secret": secrets.token_urlsafe(48),
        "accounts": accounts,
    }
    with psycopg.connect(owner, connect_timeout=15) as db:
        tables = db.execute("SELECT count(*) FROM pg_tables WHERE schemaname='public'")
        if tables.fetchone() != (0,):
            raise SystemExit("public에 테이블이 있어 중단")
        # 커밋 뒤에 비밀번호를 잃지 않도록 파일을 먼저 쓴다. 있는 파일은 덮지 않는다.
        handle = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(saved, file, indent=1)
        fill(db, password, accounts)
    print("완료")


if __name__ == "__main__":
    main(*sys.argv[1:])
