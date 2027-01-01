"""제품 계약 3.0.0: 연습인지는 서버가 준 practice로만 판단하고, practice- 증빙은 보내지 않는다.

서버 응답의 practice(와 재시도 창을 여는 발송 상태)만 바꾸고 나머지는 실제 서버 값을 쓴다.
"""

import re

import pytest
from playwright.sync_api import expect

from tests.support.w3 import REPORT, sign_in
from tests.support.w4 import (
    DELIVERY,
    RECONCILE,
    admin_at,
    assert_fits,
    box,
    failed,
    press,
    record,
    stored,
    unknown,
)

REAL_ASK = "보낸 뒤에는 취소할 수 없어요."
PRACTICE_ASK = "연습용이라 실제로 보내지는 않아요."
REAL_DONE = "보냈어요. 받는 사람이 읽었는지는 알 수 없어요."
PRACTICE_DONE = "보낸 것으로 처리했어요. 연습용이라 실제로 보내지는 않았어요."


def answer(page, pattern, **changes):
    def change(route):
        response = route.fetch()
        route.fulfill(response=response, json=response.json() | changes)

    page.route(pattern, change)


@pytest.mark.parametrize("later", [False, True])
@pytest.mark.parametrize("sent", [False, True])
def test_x03_screen_follows_each_practice(page, desk, api, later, sent):
    """later는 보고서(지금 서버 설정), sent는 이미 접수한 발송의 값이다."""
    report = failed(api, desk)
    answer(page, REPORT, practice=later)
    answer(page, DELIVERY, practice=sent)
    sign_in(page, desk.org.approver, f"/reports?reportId={report}")
    # 확인 창은 보고서의 값만 본다. 보내지 못한 발송은 연습 완료로 적지 않는다.
    expect(box(page)).to_contain_text("보내지 못했어요")
    expect(box(page)).not_to_contain_text("연습용")
    press(page, "다시 보내기").click()
    dialog = page.get_by_role("dialog", name="다시 보낼까요?")
    expect(dialog).to_contain_text(PRACTICE_ASK if later else REAL_ASK)
    expect(dialog).not_to_contain_text(REAL_ASK if later else PRACTICE_ASK)
    dialog.get_by_role("button", name="취소").click()
    # 결과는 발송의 값만 본다.
    page.unroute(DELIVERY)
    answer(page, DELIVERY, practice=sent, state="ACCEPTED")
    page.reload()
    sign_in(page, desk.org.approver, None)
    expect(box(page)).to_contain_text(PRACTICE_DONE if sent else REAL_DONE)
    expect(box(page)).not_to_contain_text(REAL_DONE if sent else PRACTICE_DONE)
    assert stored(report) == (1, "FAILED", 1, "APPROVED", 5)


@pytest.mark.parametrize("viewport", [360, 1440], indirect=True)
def test_x14_practice_evidence_is_locked(page, desk, api, viewport):
    report = unknown(api, desk)
    before = stored(report)
    asked = record(page, RECONCILE)
    admin_at(page, desk.org, "/history")
    page.get_by_role("link", name="확인하러 가기").click()
    press(page, "도착했어요").click()
    field = box(page).get_by_role("textbox", name=re.compile("확인 번호"))
    submit = press(page, "결과 기록하기")
    hint = "이름이나 연락처는 적지 마세요."
    expect(field).to_have_accessible_description(re.compile(re.escape(hint)))
    for text in ("practice-1", "  practice-1"):
        field.fill(text)
        expect(submit).to_be_disabled()
        expect(field).to_have_attribute("aria-invalid", "true")
        expect(box(page)).to_contain_text("연습 기록이라 쓸 수 없어요.")
    field.press("Enter")
    expect(page.get_by_role("dialog")).to_have_count(0)
    assert_fits(page, viewport)
    field.fill("mail-practice-1")
    expect(submit).to_be_enabled()
    expect(box(page)).to_contain_text(hint)
    assert asked == [] and stored(report) == before
