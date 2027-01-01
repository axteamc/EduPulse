"""승인 입력표와 DB에서 관측한 결과를 별도로 계산한다."""

import hashlib
import json

from fastapi.testclient import TestClient
import psycopg
from psycopg import sql

from tests.support.http import auth

REPORT = "00000000-0000-4000-8000-000000000031"
KEY = "00000000-0000-4000-8000-000000000032"
RIGHTS = {
    "organizations": "S",
    "accounts": "S",
    "recipients": "S",
    "commands": "SID",
    "batches": "SIU",
    "events": "SI",
    "import_rows": "SI",
    "data_quality_logs": "SI",
    "reports": "SIU",
    "generations": "SIU",
    "llm_call_logs": "SIU",
    "deliveries": "SIU",
    "delivery_attempts": "SIU",
    "report_audit_logs": "SI",
    "course_assignments": "S",
    "course_catalog": "SI",
    "lessons": "SI",
    "concepts": "SI",
    "event_lessons": "SI",
    "quiz_results": "SI",
    "questions": "SI",
    "enrollments": "SI",
    "question_analyses": "SIU",
    "question_labels": "SI",
}


def digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def prepare(db):
    batch, author, recipient = db.execute("""SELECT b.id,b.creator_id,r.id
        FROM batches b JOIN recipients r USING(org_id)
        WHERE b.org_id='O1' AND r.masked_label='group'""").fetchone()
    facts = dict(
        batchId=str(batch),
        weekStart="2025-02-24",
        courseId=None,
        metricVersion="v1",
        rendererVersion="v2",
        personal=None,
        metrics=dict(
            observed=4,
            active=1,
            activeRate=25,
            sessions=2,
            meanMinutes=30,
            progressPairs=1,
            meanProgress=20,
            watch=2,
            high=1,
            stalled=0,
            riskTotal=3,
        ),
    )
    source = dict(
        body="합성 주간 보고서\n활동 요약",
        facts=facts,
        channel="EMAIL",
        recipientId=str(recipient),
        recipientVersion=1,
        rendererVersion="v2",
    )
    with db.transaction():
        gen = db.execute(
            """INSERT INTO generations
            (org_id,kind,id,batch_id,creator_id,week_start,recipient_id,recipient_version,
            facts,metric_version,state) VALUES
            ('O1','ORG_SUMMARY',gen_random_uuid(),%s,%s,'2025-02-24',%s,1,%s,'v1','SUCCEEDED')
            RETURNING id""",
            (batch, author, recipient, json.dumps(facts)),
        ).fetchone()[0]
        db.execute(
            """INSERT INTO reports
            (org_id,kind,id,generation_id,author_id,week_start,recipient_id,recipient_version,
             status,version,body) VALUES ('O1','ORG_SUMMARY',%s,%s,%s,'2025-02-24',%s,1,'PENDING',2,%s)""",
            (REPORT, gen, author, recipient, source["body"]),
        )
    assert db.execute("SELECT status,version FROM reports").fetchall() == [
        ("PENDING", 2)
    ]
    assert db.execute("SELECT count(*) FROM commands").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM report_audit_logs").fetchone() == (0,)
    return digest(source)


def approve():
    from main import app

    with TestClient(app) as client:
        headers = auth(client, "p1") | {"Idempotency-Key": KEY}
        response = client.post(
            f"/api/v1/orgs/O1/reports/{REPORT}/approve",
            headers=headers,
            json={"version": 2},
        )
        assert response.status_code == 200
        body = response.json()
        assert body == dict(status="APPROVED", version=3, reportId=REPORT)
        return dict(
            status=response.status_code,
            approved=[body["status"], body["version"]],
            response=digest(body),
        )


def restricted(url):
    with psycopg.connect(url, autocommit=True) as api:
        assert api.execute("SELECT current_user,count(*) FROM accounts").fetchone() == (
            "d0_api",
            6,
        )
        for query in (
            "UPDATE report_audit_logs SET action=action",
            "DELETE FROM report_audit_logs",
        ):
            try:
                with api.transaction(force_rollback=True):
                    api.execute(query)
            except psycopg.errors.InsufficientPrivilege:
                continue
            raise AssertionError("감사 변경 허용")


def approval(db):
    (row,) = db.execute("""SELECT r.org_id,r.id,r.version,r.approved_by,r.approved_at,
        r.approval_hash,r.body,g.facts,t.channel,r.recipient_id,r.recipient_version
        FROM reports r JOIN generations g ON (r.org_id,r.generation_id)=(g.org_id,g.id)
        JOIN recipients t ON (r.org_id,r.recipient_id)=(t.org_id,t.id)
        WHERE r.status='APPROVED'""").fetchall()
    org, report, version, actor, when, stored, body, facts, channel, recipient, rev = (
        row
    )
    computed = digest(
        dict(
            body=body,
            facts=facts,
            channel=channel,
            recipientId=str(recipient),
            recipientVersion=rev,
            rendererVersion=facts["rendererVersion"],
        )
    )
    return dict(
        org=org,
        report=str(report),
        version=version,
        actor=str(actor),
        time=when.isoformat(),
        stored=stored,
        computed=computed,
    )


def snapshot(db):
    rights, counts, contents = {}, {}, {}
    for table, owner, perms, columns, grants, column_grants in db.execute("""
        SELECT tablename,tableowner,
        ARRAY(SELECT p FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE',
          'TRUNCATE','REFERENCES','TRIGGER']) p
          WHERE has_table_privilege('d0_api',format('public.%I',tablename),p)),
        ARRAY(SELECT p FROM unnest(ARRAY['SELECT','INSERT','UPDATE','REFERENCES']) p
          WHERE has_any_column_privilege('d0_api',format('public.%I',tablename),p)),
        ARRAY(SELECT p FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE',
          'TRUNCATE','REFERENCES','TRIGGER']) p
          WHERE has_table_privilege('d0_api',format('public.%I',tablename),
                                    p || ' WITH GRANT OPTION')),
        ARRAY(SELECT p FROM unnest(ARRAY['SELECT','INSERT','UPDATE','REFERENCES']) p
          WHERE has_any_column_privilege('d0_api',format('public.%I',tablename),
                                         p || ' WITH GRANT OPTION'))
        FROM pg_tables WHERE schemaname='public'"""):
        rights[table] = [
            owner,
            "".join(p[0] for p in perms),
            "".join(p[0] for p in columns),
            grants,
            column_grants,
        ]
        rows = db.execute(
            sql.SQL("SELECT to_jsonb(t) FROM public.{} t ORDER BY to_jsonb(t)").format(
                sql.Identifier(table)
            )
        ).fetchall()
        counts[table] = by_org = {"total": len(rows)}
        for (row,) in rows:
            if "org_id" in row:
                org = row["org_id"] or "global"
                by_org[org] = by_org.get(org, 0) + 1
        contents[table] = digest(rows)
    accounts = db.execute(
        "SELECT id::text,org_id,role,active FROM accounts ORDER BY id"
    ).fetchall()
    return dict(
        rights=rights,
        counts=counts,
        contents=contents,
        accounts=[list(a) for a in accounts],
        approval=approval(db),
    )


def check_base(db, result):
    snap = result["snapshot"]
    assert snap["rights"] == {
        k: ["postgres", v, v.replace("D", ""), [], []] for k, v in RIGHTS.items()
    }
    actor = db.execute(
        "SELECT id FROM accounts WHERE email='p1@example.test'"
    ).fetchone()[0]
    a = snap["approval"]
    assert (a["org"], a["report"], a["version"], a["actor"]) == (
        "O1",
        REPORT,
        3,
        str(actor),
    )
    assert a["stored"] == a["computed"] == result["expected"]
    assert db.execute("""SELECT actor_id,action,before_status,after_status,version
        FROM report_audit_logs""").fetchall() == [
        (actor, "APPROVE", "PENDING", "APPROVED", 3)
    ]
    assert db.execute(
        "SELECT actor_id,request_key::text,response_code FROM commands"
    ).fetchall() == [(actor, KEY, 200)]
    assert all(
        snap["counts"][t]["total"] == 0 for t in ("deliveries", "delivery_attempts")
    )


def difference(base, current):
    for key in ("counts", "rights", "accounts"):
        if base[key] != current[key]:
            return key
    for key in ("computed", "stored"):
        if base["approval"][key] != current["approval"][key]:
            return key
    if base != current:
        return "content"
    return None


def drift(db, base):
    detected = {}
    for name, query in {
        "missing": "DELETE FROM events WHERE org_id='O2' AND event_id='E1'",
        "grant": "GRANT UPDATE ON report_audit_logs TO d0_api",
        "revoke": "REVOKE SELECT ON accounts FROM d0_api",
        "body": "UPDATE reports SET body='변경' WHERE org_id='O1'",
        "hash": "UPDATE reports SET approval_hash=repeat('0',64) WHERE org_id='O1'",
    }.items():
        with db.transaction(force_rollback=True):
            db.execute(query)
            detected[name] = difference(base, snapshot(db))
    assert snapshot(db) == base
    return detected
