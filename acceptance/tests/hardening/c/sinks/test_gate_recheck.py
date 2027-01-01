"""선점 직후의 변경도 전송 직전 재검증에서 막아야 한다."""

import pytest
from modules.delivery import worker
from sqlalchemy import text

from tests.hardening.c.sinks.answers import prepare
from tests.hardening.c.sinks.checks import check_http, claim, observe
from tests.hardening.c.sinks.support import NOW, ORG, laboratory


@pytest.mark.parametrize(
    ("change", "error"),
    [("withdraw", "RECIPIENT_CHANGED"), ("facts", "APPROVAL_MISMATCH")],
)
def test_gate_recheck_after_claim(change, error, caplog, capfd):
    with observe(caplog, capfd), laboratory() as lab:
        expected = prepare(lab, "personal", "normal")
        state = lab.read()
        attempt = claim(lab, state, expected)
        report = state["reports"][expected.report,]
        with lab.owner.begin() as tx:
            if change == "withdraw":
                updated = tx.execute(
                    text("""UPDATE recipients SET revoked_at=:now, version=version+1
                            WHERE org_id=:org AND id=:id"""),
                    dict(org=ORG, id=report["recipient_id"], now=NOW),
                )
            else:
                # 표시 문구와 렌더러는 그대로 두고 지문 입력만 바꾼다.
                updated = tx.execute(
                    text("""UPDATE generations
                            SET facts=jsonb_set(facts, '{metrics,sessions}', '3')
                            WHERE org_id=:org AND id=:id"""),
                    dict(org=ORG, id=report["generation_id"]),
                )
            assert updated.rowcount == 1

        outcome = worker.dispatch(attempt)
        assert outcome.applied
        assert (outcome.state, outcome.error_code) == ("FAILED", error)
        assert worker.run_once() is None
        assert not lab.sinks.calls and not any(lab.sinks.boxes.values())
        final = lab.read()
        assert (
            final["deliveries"][expected.delivery,]["approval_hash"] == expected.digest
        )
        assert final["reports"][expected.report,]["approval_hash"] == expected.digest
        assert final["audit"][expected.report, 6]["reason"] == error
        check_http(lab, expected, "FAILED", None, error)
