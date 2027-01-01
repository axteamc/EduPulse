"""시연 DB 설치·갱신 명령을 빈 PostgreSQL에서 확인한다. 운영 DB 주소를 받지 않는다.

    docker run -d --name x-db -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16
    docker run --rm --network container:x-db -v "$PWD:/repo:ro" <api 이미지> \
        python -B /repo/tools/cloudrun/verify_db.py

설치한 DB와 옛 버전에서 올린 DB를 따로 만든다. 갱신은 두 번 하고 결과가 같은지 본다.
"""

import psycopg

from init_db import body, fill
from update_db import MIGRATIONS, update

OWNER = "postgresql://postgres@127.0.0.1/"
STATE = (
    "SELECT t::text FROM accounts t ORDER BY 1",
    "SELECT t::text FROM course_assignments t ORDER BY 1",
    "SELECT t::text FROM recipients t ORDER BY 1",
    "SELECT tablename,policyname,cmd,qual,with_check FROM pg_policies ORDER BY 1,2",
    "SELECT relname,relrowsecurity FROM pg_class WHERE relkind='r'"
    " AND relnamespace='public'::regnamespace ORDER BY 1",
    "SELECT table_name,column_name,privilege_type FROM information_schema.column_privileges"
    " WHERE grantee='d0_api' ORDER BY 1,2,3",
    "SELECT table_name,privilege_type FROM information_schema.table_privileges"
    " WHERE grantee='d0_api' ORDER BY 1,2",
)
SIGNUP = {
    ("accounts", "signup_read"),
    ("accounts", "signup_request"),
    ("accounts", "signup_approve"),
    ("accounts", "signup_reject"),
    ("course_assignments", "assignment_read"),
    ("course_assignments", "assignment_signup"),
}


def state(db):
    return [db.execute(query).fetchall() for query in STATE]


def require(ok, what):
    if not ok:
        raise SystemExit("실패: " + what)
    print("확인:", what)


def signup_only(rows):
    found = {(t, p) for t, p, *_ in rows if t in ("accounts", "course_assignments")}
    return found == SIGNUP


def main():
    with psycopg.connect(OWNER, autocommit=True) as db:
        for name in ("installed", "upgraded"):
            db.execute(f"CREATE DATABASE {name}")
    logins = [f"{x}@example.test" for x in ("r1", "p1", "r2", "p2", "admin")]
    with psycopg.connect(OWNER + "installed") as db:
        fill(db, "local-only", dict.fromkeys(logins, "local-only"))
        made = state(db)
        require(signup_only(made[3]), "설치: 계정과 배정 표에 가입 정책만 있음")
        stopped = db.execute("SELECT count(*) FROM accounts WHERE NOT active")
        require(stopped.fetchone() == (0,), "설치: 꺼진 계정 0건")
    with psycopg.connect(OWNER + "upgraded") as db:
        db.execute(body("contracts/schema.sql"))
        for name, _, _ in MIGRATIONS[:-1]:
            db.execute(body(name))
        db.execute(body("server/db/integration/seed.sql"))
        db.execute("DELETE FROM course_assignments")
        # 옛 버전이 만든 넓은 정책. 정지한 계정까지 켤 수 있었다.
        db.execute("ALTER TABLE accounts ENABLE ROW LEVEL SECURITY")
        db.execute(
            "CREATE POLICY signup_approve ON accounts FOR UPDATE TO d0_api"
            " USING (NOT active)"
        )
        update(db)
        first = state(db)
        require(first[1] == [], "갱신: 배정 없던 교육자의 배정 0건")
        require(signup_only(first[3]), "갱신: 옛 정책이 남지 않음")
        approve = [x[3] for x in first[3] if x[1] == "signup_approve"]
        require(approve == ["pending"], "갱신: 승인은 신청만 고침")
        old = db.execute("SELECT active,pending FROM accounts WHERE NOT active")
        require(set(old.fetchall()) == {(False, False)}, "갱신: 꺼진 계정은 정지")
        update(db)
        require(state(db) == first, "갱신: 두 번 해도 같음")
    print("OK")


if __name__ == "__main__":
    main()
