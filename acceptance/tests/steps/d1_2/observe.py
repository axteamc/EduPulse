"""실행 중인 DB를 관측해 마지막 줄에 JSON 하나를 낸다. 판정은 시험이 한다."""

import json
import sys

import psycopg

from tests.hardening.d.restore import baseline
from tests.support.effects import OWNER_DB, snapshot


def ledger(db):
    def pairs(query):
        return [list(r) for r in db.execute(query).fetchall()]

    return {
        "reports": pairs("SELECT status,version FROM reports ORDER BY status"),
        "deliveries": pairs(
            "SELECT r.status,d.state FROM deliveries d JOIN reports r "
            "ON (r.org_id,r.id)=(d.org_id,d.report_id)"
        ),
        "receipts": pairs("SELECT channel,count(*) FROM receipts GROUP BY channel"),
    }


def approved(db):
    """권한·계정·승인 지문까지 담은 대조본(DQ3 방식)과 같은 요약."""
    result = baseline.snapshot(db)
    return {
        "tables": snapshot(),
        "rights": result["rights"],
        "accounts": result["accounts"],
        "approval": result["approval"],
    }


def main(stage):
    with psycopg.connect(OWNER_DB, autocommit=True) as db:
        if stage == "tables":
            return snapshot()
        if stage == "ledger":
            return ledger(db)
        if stage == "prepare":
            expected = baseline.prepare(db)
            baseline.approve()
            baseline.check_base(
                db, {"snapshot": baseline.snapshot(db), "expected": expected}
            )
            return {"report": baseline.REPORT}
        if stage == "approved":
            return approved(db)
    raise SystemExit("모르는 단계: " + stage)


if __name__ == "__main__":
    print(json.dumps(main(sys.argv[1]), ensure_ascii=False))
