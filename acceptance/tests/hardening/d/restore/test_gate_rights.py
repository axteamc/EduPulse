"""복제본에서 읽기 권한 자체를 유지한 채 재위임 권한만 바꾼다."""

import psycopg
import pytest
from app.settings import LOCAL_OWNER_DB

from tests.hardening.d.restore.baseline import check_base, difference, snapshot


@pytest.mark.parametrize(
    ("grant", "probe"),
    [
        (
            "GRANT SELECT ON accounts TO d0_api WITH GRANT OPTION",
            "SELECT has_table_privilege('d0_api','accounts','SELECT WITH GRANT OPTION')",
        ),
        (
            "GRANT SELECT(password_hash) ON accounts TO d0_api WITH GRANT OPTION",
            (
                "SELECT has_column_privilege('d0_api','accounts','password_hash',"
                "'SELECT WITH GRANT OPTION')"
            ),
        ),
    ],
    ids=["table", "column"],
)
def test_gate_rights(grant, probe):
    url = LOCAL_OWNER_DB.replace("+psycopg", "").replace(
        "@db/edupulse_d0", "@b/scratch"
    )
    with psycopg.connect(url, autocommit=True) as db:
        before = snapshot(db)
        expected = before["approval"]["computed"]
        check_base(db, {"snapshot": before, "expected": expected})
        with db.transaction(force_rollback=True):
            assert db.execute(probe).fetchone() == (False,)
            db.execute(grant)
            assert db.execute(probe).fetchone() == (True,)
            after = snapshot(db)
            changed = difference(before, after)
            try:
                check_base(db, {"snapshot": after, "expected": expected})
            except AssertionError:
                rejected = True
            else:
                rejected = False
        assert snapshot(db) == before
        assert (changed, rejected) == ("rights", True)
