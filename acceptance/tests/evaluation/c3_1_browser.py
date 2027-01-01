"""공유 신호 폴더에는 단계 이름만 남긴다."""

from pathlib import Path
from time import monotonic, sleep
from playwright.sync_api import sync_playwright, expect
from tests.support.orgs import rows
from tests.support.w3 import sign_in, sign_out, action
from tests.support.w4 import box, press

root = Path("/trial")


def inspect(page, stage, version, status):
    deadline = monotonic() + 90
    while not (root / stage).exists():
        if monotonic() > deadline:
            raise TimeoutError(stage)
        sleep(0.2)
    ((report, v, s, batch),) = rows(
        """SELECT r.id,r.version,r.status,g.batch_id FROM reports r JOIN generations g
      ON (r.org_id,r.generation_id)=(g.org_id,g.id) WHERE r.org_id=%s AND r.parent_id IS NOT NULL""",
        "O1",
    )
    assert (v, s) == (version, status)
    if stage == "pending":
        sign_in(page, "r1", f"/home?batchId={batch}&weekStart=2025-02-17")
        expect(page.get_by_test_id("hero")).to_have_text("50.00%")
        sign_out(page)
    if stage in ("pending", "approved", "sent"):
        sign_in(page, "p1", f"/reports/approvals?reportId={report}")
        expect(page.get_by_test_id("version")).to_have_text(f"v{version}")
        if stage == "pending":
            expect(action(page, "승인")).to_be_enabled()
            expect(box(page).get_by_role("button")).to_be_disabled()
        if stage == "approved":
            expect(press(page, "발송")).to_be_enabled()
        sign_out(page)
    if stage in ("failed", "unknown"):
        for role in ("r1", "p1"):
            sign_in(page, role, f"/reports?reportId={report}")
            if stage == "failed" and role == "p1":
                expect(press(page, "재시도")).to_be_enabled()
            else:
                expect(box(page)).to_contain_text(
                    "관리자가" if stage == "unknown" else "승인자가"
                )
                expect(box(page).get_by_role("button")).to_have_count(0)
            sign_out(page)
        if stage == "unknown":
            sign_in(page, "admin", "/reports/history")
            page.get_by_label("대상 기관").select_option("O1")
            page.get_by_role("link", name="대사하러 가기").click()
            expect(press(page, "대사 · 접수 확인")).to_be_enabled()
            sign_out(page)
    if stage == "sent":
        sign_in(page, "r1", "/reports/history")
        expect(page.locator("main")).to_contain_text("발송 접수")
        sign_out(page)
    (root / (stage + ".ok")).touch()
    print(stage, "ok", flush=True)


if __name__ == "__main__":
    with sync_playwright() as pw, pw.chromium.launch() as browser:
        page = browser.new_page(base_url="http://localhost", locale="ko-KR")
        inspect(page, "pending", 3, "PENDING")
        inspect(page, "approved", 4, "APPROVED")
        recovery = (root / "recover").exists()
        if recovery:
            inspect(page, "failed", 6, "APPROVED")
            inspect(page, "unknown", 8, "APPROVED")
        inspect(page, "sent", 9 if recovery else 6, "SENT")
