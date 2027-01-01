"""승인 전에 고정한 입력으로 승인·큐 등록의 전체 변경분을 예측한다."""

import hashlib
import json
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import text

from tests.hardening.c.sinks.support import NOW, ORG, ROOT, ROUTING
from tests.support.http import assert_contract


@dataclass(frozen=True)
class Expected:
    name: str
    report: UUID
    delivery: UUID
    request: UUID
    digest: str
    source: dict


def sha(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def public(value):
    if any(
        part in str(value)
        for _, ref, address in ROUTING.values()
        for part in (ref, address)
    ):
        raise AssertionError("수신처 원문 또는 비밀 참조 노출")


def compare(lab, expected):
    actual = lab.read()
    public(actual["audit"])
    for table, rows in expected.items():
        if actual[table] != rows:
            raise AssertionError(f"{table} 변경분 불일치")


def audit(report, version, actor, action, request, body, reason=None):
    return dict(
        org_id=ORG,
        report_id=report,
        version=version,
        actor_id=actor,
        action=action,
        before_status="PENDING" if version == 4 else "APPROVED",
        after_status="SENT" if action == "ACCEPTED" else "APPROVED",
        reason=reason,
        request_id=request,
        body_hash=sha(body),
        recorded_at=NOW,
    )


def command(lab, state, report, source, digest, operation):
    approving = operation == "approve"
    version, code = (4, 200) if approving else (5, 202)
    key = uuid4()
    path = f"{ROOT}/reports/{report}/{operation}"
    headers = lab.headers | {"Idempotency-Key": str(key)}
    response = lab.client.post(path, json={"version": version - 1}, headers=headers)
    public(response.text)
    request = UUID(response.headers["X-Request-Id"])
    assert request == key
    assert response.status_code == code
    assert_contract(response, operation)
    result = dict(reportId=str(report), version=version, status="APPROVED")
    row = state["reports"][report,]
    row.update(version=version, updated_at=NOW)
    delivery = None
    if approving:
        row.update(
            status="APPROVED",
            approved_by=lab.actor,
            approved_at=NOW,
            approval_hash=digest,
        )
    else:
        delivery = UUID(response.json()["deliveryId"])
        result["deliveryId"] = str(delivery)
        state["deliveries"][delivery,] = dict(
            org_id=ORG,
            id=delivery,
            report_id=report,
            requested_by=lab.actor,
            approval_hash=digest,
            state="QUEUED",
            created_at=NOW,
            lease_until=None,
            accepted_at=None,
            provider_ref=None,
            error_code=None,
        )
    assert response.json() == result
    state["audit"][report, version] = audit(
        report,
        version,
        lab.actor,
        "APPROVE" if approving else "QUEUE",
        request,
        source["body"],
    )
    saved = lab.read()["commands"][key,]
    assert saved["operation"] == "POST " + path
    assert (saved["response_code"], saved["response_body"]) == (code, result)
    state["commands"][key,] = saved
    compare(lab, state)
    return delivery, request


def inject(lab, state, expected, case):
    row = state["reports"][expected.report,]
    params = dict(org=ORG, now=NOW, bad="0" * 64)
    if case in ("withdraw", "revoked"):
        params.update(id=row["recipient_id"], delta=int(case == "withdraw"))
        statement = """UPDATE recipients SET revoked_at=:now, version=version+:delta
                       WHERE org_id=:org AND id=:id"""
        state["recipients"][params["id"],].update(
            revoked_at=NOW, version=3 + params["delta"]
        )
    elif case == "missing":
        params["id"] = row["generation_id"]
        statement = """UPDATE generations SET facts=facts-'rendererVersion'
                       WHERE org_id=:org AND id=:id"""
        del state["generations"][params["id"],]["facts"]["rendererVersion"]
    elif case == "report_hash":
        params["id"] = expected.report
        statement = "UPDATE reports SET approval_hash=:bad WHERE org_id=:org AND id=:id"
        row["approval_hash"] = params["bad"]
    elif case == "delivery_hash":
        params["id"] = expected.delivery
        statement = (
            "UPDATE deliveries SET approval_hash=:bad WHERE org_id=:org AND id=:id"
        )
        state["deliveries"][expected.delivery,]["approval_hash"] = params["bad"]
    else:
        assert case in ("normal", "reject", "unavailable")
        return
    with lab.owner.begin() as tx:
        assert tx.execute(text(statement), params).rowcount == 1
    compare(lab, state)


def prepare(lab, name, case):
    # 입력표는 이미 LF·NFC이고 수치는 정수뿐이다. DB에서 정답을 역산하지 않는다.
    serialized = json.dumps(
        lab.sources[name], sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    source = json.loads(serialized)
    digest = sha(serialized)
    assert source["rendererVersion"] == source["facts"]["rendererVersion"] == "v2"
    report = lab.ids[name]
    state = lab.read()
    row = state["reports"][report,]
    assert (row["body"], str(row["recipient_id"]), row["recipient_version"]) == (
        source["body"],
        source["recipientId"],
        source["recipientVersion"],
    )
    assert state["generations"][row["generation_id"],]["facts"] == source["facts"]
    recipient = state["recipients"][row["recipient_id"],]
    assert (recipient["channel"], recipient["secret_ref"]) == ROUTING[name][:2]
    assert recipient["version"] == source["recipientVersion"]
    personal = source["facts"]["personal"]
    assert recipient["user_id"] == (personal["userId"] if personal else None)
    calls = len(lab.sinks.calls)
    command(lab, state, report, source, digest, "approve")
    delivery, request = command(lab, state, report, source, digest, "send")
    expected = Expected(name, report, delivery, request, digest, source)
    inject(lab, state, expected, case)
    assert len(lab.sinks.calls) == calls
    return expected
