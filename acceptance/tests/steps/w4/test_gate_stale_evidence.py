"""앞선 불명 건에 적던 증빙이 다음 시도의 대사에 쓰이지 않는다."""

import re

import psycopg
from playwright.sync_api import expect

from tests.support.orgs import rows
from tests.support.screens import OWNER_DB
from tests.support.w3 import report_link
from tests.support.w4 import admin_at, box, call, press, unknown, wait_state


def test_gate_evidence_of_earlier_attempt_is_not_reused(page, desk, api):
    report = unknown(api, desk)
    delivery = rows("SELECT id FROM deliveries WHERE report_id=%s", report)[0][0]
    admin_at(page, desk.org, "/history")
    page.get_by_role("link", name="확인하러 가기").click()
    press(page, "도착했어요").click()
    evidence = box(page).get_by_role("textbox", name=re.compile("확인 번호"))
    evidence.fill("prov-attempt-1")
    page.get_by_role("link", name="보고서 목록").first.click()
    row = report_link(page, report)
    expect(row).to_be_visible()

    # 그 사이 다른 관리자가 미접수로 대사하고, 재시도한 발송이 다시 불명이 된다.
    path = f"{desk.org.id}/deliveries/{delivery}"
    body = {"version": 4, "outcome": "FAILED", "evidenceRef": "prov-other"}
    call(api, "admin", "POST", f"{path}/reconcile", body)
    call(api, desk.org.approver, "POST", f"{path}/retry", {"version": 5})
    wait_state(report, "FAILED")
    with psycopg.connect(OWNER_DB) as db:
        db.execute(
            """INSERT INTO delivery_attempts (org_id,delivery_id,attempt_no,started_at,outcome)
            VALUES (%s,%s,3,now(),'SENDING')""",
            (desk.org.id, delivery),
        )
        db.execute(
            "UPDATE deliveries SET state='SENDING', lease_until=now() WHERE id=%s",
            (delivery,),
        )
    wait_state(report, "UNKNOWN")

    row.click()
    expect(page.get_by_test_id("version")).to_have_text("8번째 저장본")
    press(page, "도착했어요").click()
    expect(evidence).to_be_visible()
    expect(evidence).to_have_value("")
