"""관문 뒤 적대적 리뷰: 대사 안내의 권한과 상세의 잘린 감사 이력."""

import pytest
from playwright.sync_api import expect

from tests.support.reports import add_report
from tests.support.w3 import sign_in, tile
from tests.support.w4 import AUDIT, add_audit, unknown


@pytest.mark.parametrize("role", ["requester", "approver"])
def test_adv_reconcile_band_is_only_for_admin(page, desk, api, role):
    """결과 불명이 실제로 있어도 관리자가 아니면 확인하러 가기를 보이지 않는다."""
    unknown(api, desk)
    sign_in(page, getattr(desk.org, role), "/history")
    expect(tile(page, "도착 확인 필요")).to_contain_text("1건")
    expect(page.get_by_role("link", name="확인하러 가기")).to_have_count(0)


@pytest.mark.parametrize(("count", "told"), [(30, 0), (31, 1)])
def test_adv_report_history_tells_when_cut(page, desk, count, told):
    """기록이 30건을 넘을 때만 일부라고 알린다."""
    report = add_report(desk.org, desk.batch, desk.mail, version=count)
    for version in range(1, count + 1):
        add_audit(desk.org, report, version, "2025-03-02 12:00+09")
    with page.expect_response(AUDIT) as audit:
        sign_in(page, desk.org.requester, f"/reports?reportId={report}")
    log = page.get_by_role("region", name="이 보고서의 기록")
    expect(log.get_by_role("listitem")).to_have_count(30)
    assert audit.value.json()["items"][0]["version"] == count
    expect(log.get_by_role("listitem").first).to_contain_text("글을 고쳤어요")
    expect(log).not_to_contain_text(f"v{count}")
    expect(log.get_by_text("최근 30건만 보여요.")).to_have_count(told)
