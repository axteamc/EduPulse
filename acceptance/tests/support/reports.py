"""화면 시험용 합성 수신처와 리포트. 화면을 거치지 않고 DB에 직접 저장한다."""

import json
from uuid import uuid4

import psycopg

from tests.support.orgs import Org
from tests.support.effects import OWNER_DB

WEEK = "2025-02-17"
BODY = "## 요약\n학습 흐름을 살펴봤어요.\n\n## 권장 행동\n짧은 안내를 보내 주세요."
METRICS = {
    "observed": 412,
    "active": 238,
    "activeRate": 57.77,
    "sessions": 1284,
    "meanMinutes": 41.36,
    "progressPairs": 10,
    "meanProgress": 20.5,
    "watch": 31,
    "high": 48,
    "stalled": 2,
    "riskTotal": 80,
}


def add_recipient(
    org: Org,
    label: str,
    *,
    user: str | None = None,
    channel: str = "EMAIL",
    available: bool = True,
) -> str:
    key = str(uuid4())
    with psycopg.connect(OWNER_DB) as db:
        db.execute(
            """INSERT INTO recipients VALUES (%s,%s,%s,%s,%s,%s,1,%s,now(),NULL)""",
            (org.id, key, user, channel, label, f"mock/{key}", available),
        )
    return key


def change_recipient(org: Org, recipient: str) -> None:
    with psycopg.connect(OWNER_DB) as db:
        db.execute(
            "UPDATE recipients SET version=version+1 WHERE org_id=%s AND id=%s",
            (org.id, recipient),
        )


def add_report(
    org: Org,
    batch: str,
    recipient: str,
    *,
    status: str = "DRAFT",
    version: int = 1,
    week: str = WEEK,
    course: str | None = None,
    body: str = BODY,
    personal: dict | None = None,
    metrics: dict | None = None,
    author: str | None = None,
    updated: str = "2025-03-03 09:00+09",
    renderer: str = "v2",
    kind: str | None = None,
    extra: dict | None = None,
) -> str:
    report, generation = str(uuid4()), str(uuid4())
    creator = author or org.creator
    facts = {
        "batchId": batch,
        "weekStart": week,
        "courseId": course,
        "metrics": METRICS | (metrics or {}),
        "personal": personal,
        "metricVersion": "v1",
        "rendererVersion": renderer,
    } | (extra or {})
    kind = kind or ("PERSONAL_COACHING" if personal else "ORG_SUMMARY")
    approved = status in ("APPROVED", "SENT")
    with psycopg.connect(OWNER_DB) as db:
        approver = db.execute(
            "SELECT id FROM accounts WHERE org_id=%s AND role='APPROVER'", (org.id,)
        ).fetchone()[0]
        db.execute(
            """INSERT INTO generations (org_id,kind,id,batch_id,creator_id,week_start,course_id,
            recipient_id,recipient_version,facts,metric_version,state,created_at,finished_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,1,%s,'v1','SUCCEEDED',%s,%s)""",
            (
                *(org.id, kind, generation, batch, creator, week, course, recipient),
                *(json.dumps(facts), updated, updated),
            ),
        )
        db.execute(
            """INSERT INTO reports (org_id,kind,id,generation_id,author_id,week_start,course_id,
            recipient_id,recipient_version,status,version,body,approved_by,approved_at,
            approval_hash,sent_at,rejection_reason,created_at,updated_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,1,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                *(org.id, kind, report, generation, creator, week, course, recipient),
                *(status, version, body),
                approver if approved else None,
                updated if approved else None,
                "a" * 64 if approved else None,
                updated if status == "SENT" else None,
                "근거 설명이 부족해요." if status == "REJECTED" else None,
                *(updated, updated),
            ),
        )
    return report


def edit_elsewhere(org: Org, report: str, body: str, status: str | None = None) -> None:
    """다른 탭이나 다른 사람이 먼저 바꾼 상황."""
    with psycopg.connect(OWNER_DB) as db:
        db.execute(
            """UPDATE reports SET body=%s, version=version+1, status=coalesce(%s,status),
            updated_at=now() WHERE org_id=%s AND id=%s""",
            (body, status, org.id, report),
        )
