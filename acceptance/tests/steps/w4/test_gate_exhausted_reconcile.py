"""EP-08: 3회를 다 쓴 발송을 미접수로 대사할 때 확인 창이 실제 결과를 말한다."""

import re

from playwright.sync_api import expect

from tests.support.w3 import confirm
from tests.support.w4 import add_attempts, admin_at, box, press, result, stored, unknown


def test_gate_exhausted_reconcile_does_not_promise_retry(page, desk, api):
    report = unknown(api, desk)
    add_attempts(report, 2, 3)
    admin_at(page, desk.org, "/history")
    page.get_by_role("link", name="확인하러 가기").click()
    press(page, "도착하지 않았어요").click()
    box(page).get_by_role("textbox", name=re.compile("확인 번호")).fill("prov-3")
    press(page, "결과 기록하기").click()
    said = page.get_by_role("dialog").inner_text()
    confirm(page, "도착하지 않음")
    # 확인 창에도 같은 문구가 있으므로 처리가 끝난 것을 먼저 확인한다.
    expect(result(page)).to_contain_text("도착하지 않은 것으로 기록했어요")
    expect(box(page)).to_contain_text("세 번 모두 시도해서 더 보낼 수 없어요.")
    assert stored(report) == (1, "FAILED", 3, "APPROVED", 5)
    assert "교육 관리자가 다시 보낼 수 있게 돼요" not in said
