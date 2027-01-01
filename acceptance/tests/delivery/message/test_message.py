"""받는 사람에게 가는 글(rendererVersion v2). 생성부터 모의 수신기까지 실제 경로로 확인한다."""

import json
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from main import app
from modules.delivery import worker as delivery
from modules.generation import worker as generation
from sqlalchemy import create_engine, text

from tests.delivery.sinks import MockSink, SinkAdapter
from tests.support.http import auth

OWNER_URL = "postgresql+psycopg://postgres:local-owner-only@db/edupulse_d0"
CASES = json.loads(
    (Path(__file__).parents[2] / "steps/w3/message.json").read_text(encoding="utf-8")
)
WEEK = "2025-02-17"


@pytest.fixture
def owner():
    eng = create_engine(OWNER_URL, pool_pre_ping=True)
    yield eng
    eng.dispose()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_message_matches_shared_cases(case):
    from modules.delivery.message import render_message

    assert render_message(case["facts"], case["body"]) == case["message"]


@pytest.mark.parametrize(
    "facts",
    [
        {},
        {"rendererVersion": "v3"},
        {"rendererVersion": "v2"},
        CASES[0]["facts"] | {"metrics": {"observed": 1}},
        CASES[0]["facts"] | {"weekStart": "02.17"},
        CASES[0]["facts"]
        | {"metrics": CASES[0]["facts"]["metrics"] | {"activeRate": "x"}},
        CASES[3]["facts"] | {"personal": {"gapDays": 1, "lastActive": None}},
    ],
)
def test_message_refuses_unknown_or_broken_facts(facts):
    from modules.delivery.message import render_message

    with pytest.raises(ValueError):
        render_message(facts, "본문")


class Org:
    """시험 하나가 쓰는 기관. U-1은 주 안에서, U-2는 14일 전에 마지막으로 활동했다."""

    def __init__(self, owner):
        self.owner = owner
        self.id = "M" + uuid4().hex[:10]
        self.name = self.id.lower()
        self.batch = str(uuid4())
        self.recipients = {}
        requester = uuid4()
        with owner.begin() as db:
            db.execute(
                text("INSERT INTO organizations VALUES (:o, :n)"),
                {"o": self.id, "n": self.name},
            )
            for account, letter, role in (
                (requester, "r", "REQUESTER"),
                (uuid4(), "p", "APPROVER"),
            ):
                db.execute(
                    text(
                        """INSERT INTO accounts (id,org_id,email,password_hash,role,active)
                        SELECT :id, :o, :mail, password_hash, :role, true
                        FROM accounts WHERE email='r1@example.test'"""
                    ),
                    {
                        "id": account,
                        "o": self.id,
                        "mail": f"{letter}-{self.name}@example.test",
                        "role": role,
                    },
                )
            db.execute(
                text(
                    """INSERT INTO course_assignments (org_id,id,account_id,start_on)
                    VALUES (:o, :id, :id, '2020-01-01')"""
                ),
                {"o": self.id, "id": requester},
            )
            db.execute(
                text(
                    """INSERT INTO batches (org_id,id,creator_id,file_hash,date_from,
                    date_until,unit,rule_version,state,created_at,finished_at)
                    VALUES (:o,:b,:c,repeat('a',64),'2025-01-01','2025-02-24','PERCENT',
                    'v1','SUCCEEDED',now(),now())"""
                ),
                {"o": self.id, "b": self.batch, "c": requester},
            )
            for n, (user, at) in enumerate(
                (("U-1", "2025-02-17T09:00+09:00"), ("U-2", "2025-02-09T09:00+09:00")),
                1,
            ):
                keys = {"o": self.id, "b": self.batch, "n": n}
                db.execute(
                    text(
                        "INSERT INTO import_rows VALUES (:o,:b,:n,'ACCEPTED',repeat('0',64))"
                    ),
                    keys,
                )
                db.execute(
                    text(
                        """INSERT INTO events (org_id,batch_id,event_id,row_no,event_time,
                        event_name,user_id,course_id,eligible)
                        VALUES (:o,:b,:e,:n,:at,'lesson_start',:u,'K1',true)"""
                    ),
                    keys | {"e": f"E{n}", "at": at, "u": user},
                )
            for user in (None, "U-2"):
                key = self.recipients[user] = str(uuid4())
                db.execute(
                    text(
                        """INSERT INTO recipients VALUES
                        (:o,:id,:u,'EMAIL','메일',:s,1,true,now(),NULL)"""
                    ),
                    {"o": self.id, "id": key, "u": user, "s": f"mock/{key}"},
                )

    def send(self, client, user, before_send=None):
        """초안 생성 → 제출 → 승인 → 발송. 수신기에 남은 글과 승인본을 돌려준다."""
        base = f"/api/v1/orgs/{self.id}"

        def call(letter, method, path, **body):
            headers = auth(client, f"{letter}-{self.name}", key=True)
            kwargs = {"json": body} if body else {}
            r = client.request(method, base + path, headers=headers, **kwargs)
            assert r.status_code < 300, r.text
            return r.json()

        ticket = call(
            "r",
            "POST",
            "/generations",
            kind="PERSONAL_COACHING" if user else "ORG_SUMMARY",
            batchId=self.batch,
            weekStart=WEEK,
            courseId=None,
            recipientId=self.recipients[user],
            recipientVersion=1,
        )
        generation.run_pending()
        path = (
            "/reports/" + call("r", "GET", f"/generations/{ticket['id']}")["reportId"]
        )
        call("r", "POST", f"{path}/submit", version=1)
        call("p", "POST", f"{path}/approve", version=2)
        call("p", "POST", f"{path}/send", version=3)
        if before_send:
            before_send(path.split("/")[-1])
        sink = MockSink("EMAIL")
        delivery.run_pending(adapters={"EMAIL": SinkAdapter(sink)})
        target = f"mock/{self.recipients[user]}"
        sent = [r.wire["body"] for r in sink.records if r.wire["targetRef"] == target]
        return sent, call("r", "GET", path)


def test_sent_message_starts_with_org_evidence(owner, client):
    sent, report = Org(owner).send(client, None)
    assert report["facts"]["rendererVersion"] == "v4"
    assert report["status"] == "SENT"
    assert "[근거]" not in report["body"]
    assert sent == [
        "[근거] 2025년 2월 17일 ~ 23일 · 기관 전체\n"
        "- 이번 주 학습 참여율 50.00% (2명 중 1명)\n"
        "- 한 번에 공부한 시간 자료 없음\n"
        "- 학습을 쉬고 있는 사람: 7~13일 0명 · 14일 이상 1명\n"
        "- 지난주 학습 참여율 0.00% (1명 중 0명) · 이번 주가 50.00%p 높음\n"
        "- 지난주 한 번에 공부한 시간 자료 없음\n"
        "- 안내가 필요한 학습자: 계속 들을지 묻기 0명 · 다시 시작 돕기 1명 · 지금 안내할 수 있는 사람 1명\n\n"
        + report["body"]
    ]


def test_sent_message_to_a_person_has_only_their_values(owner, client):
    sent, report = Org(owner).send(client, "U-2")
    assert sent == [
        "[근거] 2025년 2월 17일 ~ 23일\n- 마지막 학습일 2025년 2월 9일\n- 쉰 기간 14일\n\n"
        + report["body"]
    ]
    for hidden in ("참여율", "HIGH", "기관", "U-2"):
        assert hidden not in sent[0].split("\n\n")[0]


def test_changed_evidence_after_approval_is_not_sent(owner, client):
    org = Org(owner)

    def tamper(report_id):
        with owner.begin() as db:
            changed = db.execute(
                text(
                    """UPDATE generations SET facts=jsonb_set(facts,'{metrics,high}','9')
                    WHERE org_id=:o AND id=(SELECT generation_id FROM reports
                    WHERE org_id=:o AND id=:r)"""
                ),
                {"o": org.id, "r": report_id},
            )
            assert changed.rowcount == 1

    sent, report = org.send(client, None, before_send=tamper)
    assert sent == []
    assert report["status"] == "APPROVED"
    with owner.connect() as db:
        states = db.execute(
            text("SELECT state, error_code FROM deliveries WHERE org_id=:o"),
            {"o": org.id},
        ).all()
    assert [tuple(row) for row in states] == [("FAILED", "APPROVAL_MISMATCH")]
