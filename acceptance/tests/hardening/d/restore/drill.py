"""한 단계마다 새 프로세스와 새 연결로 관측한다."""

import json
import os
from pathlib import Path
import sys
from time import monotonic

import psycopg

from app.settings import LOCAL_DB, LOCAL_OWNER_DB

from .baseline import (
    approve,
    check_base,
    difference,
    digest,
    drift,
    prepare,
    restricted,
    snapshot,
)

from .monitor import Monitor

OUT = Path("/out")


def read(stage):
    data = json.loads((OUT / f"{stage}.json").read_text())
    assert data["run"] == os.environ["DRILL_ID"] and data["stage"] == stage
    return data


def seed(db):
    assert (
        db.execute("""SELECT
        (SELECT count(*) FROM accounts WHERE id <> md5(split_part(email,'@',1))::uuid),
        (SELECT count(*) FROM recipients WHERE id <> md5(org_id || masked_label)::uuid),
        (SELECT count(*) FROM batches b JOIN accounts a ON (b.org_id,b.creator_id)=(a.org_id,a.id)
         WHERE b.id <> md5(b.org_id)::uuid OR a.email <> 'r'||right(b.org_id,1)||'@example.test'),
        (SELECT count(*) FROM events WHERE event_id <> 'E'||row_no),
        (SELECT count(*) FROM commands), (SELECT count(*) FROM report_audit_logs),
        (SELECT count(*) FROM generations), (SELECT count(*) FROM data_quality_logs),
        (SELECT count(*) FROM llm_call_logs)""").fetchone()
        == (0,) * 9
    )
    rows = db.execute("""SELECT
        (SELECT jsonb_agg(t ORDER BY id) FROM organizations t),
        (SELECT jsonb_agg(t ORDER BY id) FROM accounts t),
        (SELECT jsonb_agg(t ORDER BY org_id,id) FROM recipients t),
        (SELECT jsonb_agg(t ORDER BY org_id,id) FROM batches t),
        (SELECT jsonb_agg(t ORDER BY org_id,row_no) FROM import_rows t),
        (SELECT jsonb_agg(t ORDER BY org_id,event_id) FROM events t),
        (SELECT count(*) FROM reports), (SELECT count(*) FROM deliveries),
        (SELECT count(*) FROM delivery_attempts)""").fetchone()
    orgs, accounts, recipients, batches, inputs, events = rows[:6]
    assert [o["id"] for o in orgs if o["active"]] == ["O1", "O2"]
    expected = {"admin": (None, "ADMIN", True), "inactive": ("O1", "REQUESTER", False)}
    for i in ("1", "2"):
        org = "O" + i
        expected["r" + i] = (org, "REQUESTER", True)
        expected["p" + i] = (org, "APPROVER", True)

        def own(items):
            return [r for r in items if r["org_id"] == org]

        assert {(r["masked_label"], r["channel"]) for r in own(recipients)} == {
            ("personal", "EMAIL"),
            ("group", "EMAIL"),
            ("slack", "SLACK"),
        }
        assert [b["state"] for b in own(batches)] == ["SUCCEEDED"]
        assert [r["row_no"] for r in own(inputs) if r["disposition"] == "ACCEPTED"] == [
            1,
            2,
        ]
        assert [e["event_id"] for e in own(events)] == ["E1", "E2"]
    assert {a["email"]: (a["org_id"], a["role"], a["active"]) for a in accounts} == {
        name + "@example.test": values for name, values in expected.items()
    }
    return digest(rows), [len(t) for t in rows[:6]] + list(rows[6:])


def install(db):
    before, counts = seed(db)
    db.execute(Path("db/seed.sql").read_text())
    again, after = seed(db)
    assert before == again and counts == after
    return dict(seed=before, again=again, counts=counts)


def main(stage, host, volume):
    database = {"restore": "restored", "drift": "scratch"}.get(stage, "edupulse_d0")
    url = LOCAL_DB.replace("@db/edupulse_d0", f"@{host}/{database}")
    os.environ["DATABASE_URL"] = url
    monitor = Monitor()
    monitor.bind()
    owner = LOCAL_OWNER_DB.replace("@db/edupulse_d0", f"@{host}/{database}")
    with psycopg.connect(owner.replace("+psycopg", ""), autocommit=True) as db:
        cluster, name, started = (
            db.execute("""SELECT system_identifier,current_database(),
            pg_postmaster_start_time() FROM pg_control_system()""").fetchone()
        )
        assert name == database and db.info.server_version // 10000 == 16
        result = dict(
            run=os.environ["DRILL_ID"],
            stage=stage,
            cluster=cluster,
            database=name,
            started=started.isoformat(),
            volume=volume,
        )
        if stage not in ("a", "b"):
            original = read(host)
            assert cluster == original["cluster"] and volume == original["volume"]
        restricted(url.replace("+psycopg", ""))
        if stage in ("a", "b"):
            result.update(install(db))
        elif stage == "isolated":
            result["seed"], result["counts"] = seed(db)
            assert result["seed"] == read("b")["seed"]
        elif stage == "base":
            result["expected"] = prepare(db)
            result.update(approve())
            result["snapshot"] = snapshot(db)
            check_base(db, result)
        elif stage == "drift":
            result["detected"] = drift(db, read("base")["snapshot"])
        else:
            result["snapshot"] = snapshot(db)
            assert difference(read("base")["snapshot"], result["snapshot"]) is None
            from modules.delivery.exports import worker

            start = monotonic()
            assert db.execute("SELECT expires_at > now() FROM commands").fetchall() == [
                (True,)
            ]
            result["replay"] = approve()["response"]
            result["workers"] = [worker(), worker()]
            result["after"] = snapshot(db)
            result["replay_seconds"] = monotonic() - start
        result["send"] = monitor.counts()
        assert result["send"] == [0, 0]
        (OUT / f"{stage}.json").write_text(json.dumps(result))


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except AssertionError:
        # Compose 자체 실패(1)와 구분한다. 관측값은 출력하지 않는다.
        print(f"DQ3 {sys.argv[1]} 단언 실패", file=sys.stderr)
        sys.exit(10)
