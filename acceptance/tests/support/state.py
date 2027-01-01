import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.auth import hasher
from sqlalchemy import text

from tests.support.http import PASSWORD

OWNER = "postgresql+psycopg://postgres:local-owner-only@db/edupulse_d0"
NOW = datetime(2025, 3, 2, 15, tzinfo=UTC)
EARLIER = NOW - timedelta(days=1)
BODY = (
    "## 요약\n학습 흐름 점검.\n\n## 관찰\n복습 진행.\n\n## 권장 행동\n학습 계획 확인."
)
EDITED = BODY.replace("학습 계획 확인.", "복습 일정을 조정하세요.")
REASON = "근거를 다시 확인해 주세요."
ROLES = {"R": "REQUESTER", "P": "APPROVER", "M": "ADMIN", "other": "REQUESTER"}


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def digest(body, facts, channel, recipient, version):
    # 합성 입력은 NFC·LF 문자열, 정수, null만 사용하므로 별도 수치 변환이 없다.
    snapshot = {
        "body": body,
        "facts": facts,
        "channel": channel,
        "recipientId": str(recipient),
        "recipientVersion": version,
        "rendererVersion": facts["rendererVersion"],
    }
    return sha(
        json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    )


def seed(db, org, accounts, status):
    password = hasher.hash(PASSWORD)
    db.execute(
        text("INSERT INTO organizations(id,name) VALUES (:org,'합성 기관')"),
        {"org": org},
    )
    for name, uid in accounts.items():
        db.execute(
            text("""INSERT INTO accounts(id,org_id,email,password_hash,role)
                    VALUES (:id,:org,:email,:pw,:role)"""),
            dict(
                id=uid,
                org=None if name == "M" else org,
                email=f"{uid}@example.test",
                pw=password,
                role=ROLES[name],
            ),
        )
        if ROLES[name] == "REQUESTER":
            db.execute(
                text("""INSERT INTO course_assignments(org_id,id,account_id,start_on)
                        VALUES (:org,:id,:id,'2020-01-01')"""),
                {"org": org, "id": uid},
            )
    shared = dict(
        org=org,
        batch=uuid4(),
        recipient=uuid4(),
        author=accounts["R"],
        earlier=EARLIER,
    )
    shared["file_hash"] = sha(str(shared["batch"]))
    db.execute(
        text("""INSERT INTO batches
        (org_id,id,creator_id,file_hash,date_from,date_until,unit,rule_version,state,created_at,finished_at)
        VALUES (:org,:batch,:author,:file_hash,'2025-02-17','2025-02-24',
                'PERCENT','v1','SUCCEEDED',:earlier,:earlier)"""),
        shared,
    )
    db.execute(
        text("""INSERT INTO recipients
        (org_id,id,channel,masked_label,secret_ref,version,active,consent_at)
        VALUES (:org,:recipient,'EMAIL','b***','secret://synthetic/b',3,true,:earlier)"""),
        shared,
    )
    # 이웃은 강좌만 다르다. 상태·버전이 같아야 대상 ID 조건이 빠진 갱신이 드러난다.
    seed_report(db, shared, accounts, status, "course-c")
    return seed_report(db, shared, accounts, status, "course-b")


def seed_report(db, shared, accounts, status, course):
    generation, report = uuid4(), uuid4()
    recipient = shared["recipient"]
    facts = {
        "batchId": str(shared["batch"]),
        "weekStart": "2025-02-17",
        "courseId": course,
        "metrics": {
            "observed": 4,
            "active": 1,
            "activeRate": 25,
            "sessions": 2,
            "meanMinutes": 30,
            "progressPairs": 1,
            "meanProgress": 20,
            "watch": 2,
            "high": 1,
            "stalled": 0,
            "riskTotal": 3,
        },
        "personal": None,
        "metricVersion": "v1",
        "rendererVersion": "v1",
    }
    approved = status in {"APPROVED", "SENT"}
    reason = "초안 보완 필요" if status == "REJECTED" else None
    params = (
        {"kind": "ORG_SUMMARY"}
        | shared
        | dict(
            gen=generation,
            report=report,
            course=course,
            facts=json.dumps(facts),
            status=status,
            body=BODY,
            reason=reason,
            approver=accounts["P"] if approved else None,
            approved=EARLIER if approved else None,
            fingerprint=digest(BODY, facts, "EMAIL", recipient, 3)
            if approved
            else None,
            sent=EARLIER if status == "SENT" else None,
        )
    )
    db.execute(
        text("""INSERT INTO generations
        (org_id,kind,id,batch_id,creator_id,week_start,course_id,recipient_id,recipient_version,
         facts,metric_version,state,created_at,finished_at)
        VALUES (:org,:kind,:gen,:batch,:author,'2025-02-17',:course,:recipient,3,
                CAST(:facts AS jsonb),'v1','SUCCEEDED',:earlier,:earlier)"""),
        params,
    )
    history = [("CREATE", "DRAFT", "R"), ("EDIT", "DRAFT", "R")]
    if status != "DRAFT":
        history.append(("SUBMIT", "PENDING", "R"))
    if approved:
        history.append(("APPROVE", "APPROVED", "P"))
    if status == "SENT":
        history.extend([("QUEUE", "APPROVED", "P"), ("ACCEPTED", "SENT", "P")])
    if status == "REJECTED":
        history.append(("REJECT", "REJECTED", "P"))
    params["version"] = len(history)
    db.execute(
        text("""INSERT INTO reports
        (org_id,kind,id,generation_id,author_id,week_start,course_id,recipient_id,recipient_version,
         status,version,body,approved_by,approved_at,approval_hash,sent_at,rejection_reason,
         created_at,updated_at)
        VALUES (:org,:kind,:report,:gen,:author,'2025-02-17',:course,:recipient,3,
                :status,:version,:body,:approver,:approved,:fingerprint,:sent,:reason,
                :earlier,:earlier)"""),
        params,
    )
    before = None
    for version, (action, after, role) in enumerate(history, 1):
        db.execute(
            text("""INSERT INTO report_audit_logs
            (org_id,report_id,version,actor_id,action,before_status,after_status,
             reason,request_id,body_hash,recorded_at)
            VALUES (:org,:report,:v,:actor,:action,:before,:after,:why,:req,:hash,:earlier)"""),
            params
            | dict(
                v=version,
                actor=accounts[role],
                action=action,
                before=before,
                after=after,
                why=reason if action == "REJECT" else None,
                req=uuid4(),
                hash=sha(BODY if version > 1 else "최초 초안"),
            ),
        )
        before = after
    seed_calls(db, params, status)
    return report, len(history)


def seed_calls(db, params, status):
    """외부 호출 표도 기존 행이 있어야 수정·삭제가 드러난다."""
    db.execute(
        text("""INSERT INTO llm_call_logs
        (org_id,id,generation_id,request_id,provider,model,template_version,
         prompt_digest,response_digest,safe_input,safe_output,started_at,latency_ms,result)
        VALUES (:org,:log,:gen,:log,'mock','synthetic','v1',
                :hash,:hash,'합성 입력','합성 출력',:earlier,1,'OK')"""),
        params | dict(log=uuid4(), hash=sha(BODY)),
    )
    if status != "SENT":
        return
    sent = params | dict(delivery=uuid4())
    db.execute(
        text("""INSERT INTO deliveries
        (org_id,id,report_id,requested_by,approval_hash,state,created_at,accepted_at,provider_ref)
        VALUES (:org,:delivery,:report,:approver,:fingerprint,'ACCEPTED',
                :earlier,:earlier,'synthetic')"""),
        sent,
    )
    db.execute(
        text("""INSERT INTO delivery_attempts
        (org_id,delivery_id,attempt_no,started_at,ended_at,outcome,provider_ref)
        VALUES (:org,:delivery,1,:earlier,:earlier,'ACCEPTED','synthetic')"""),
        sent,
    )


def snapshot(engine, org, actor):
    with engine.connect() as db:

        def rows(sql, *keys):
            result = db.execute(text(sql), {"org": org, "actor": actor}).mappings()
            return {tuple(row[k] for k in keys): dict(row) for row in result}

        return {
            "reports": rows("SELECT * FROM reports WHERE org_id=:org", "id"),
            "audit": rows(
                "SELECT * FROM report_audit_logs WHERE org_id=:org",
                "report_id",
                "version",
            ),
            "generations": rows("SELECT * FROM generations WHERE org_id=:org", "id"),
            "recipients": rows("SELECT * FROM recipients WHERE org_id=:org", "id"),
            "deliveries": rows("SELECT * FROM deliveries WHERE org_id=:org", "id"),
            "attempts": rows(
                "SELECT * FROM delivery_attempts WHERE org_id=:org",
                "delivery_id",
                "attempt_no",
            ),
            "logs": rows("SELECT * FROM llm_call_logs WHERE org_id=:org", "id"),
            "commands": rows(
                "SELECT * FROM commands WHERE actor_id=:actor", "request_key"
            ),
        }
