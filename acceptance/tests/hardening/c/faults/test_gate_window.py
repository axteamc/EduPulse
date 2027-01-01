"""관문 시험. 큐에 여러 건이 남은 채 중단."""

from datetime import timedelta

from tests.support.state import NOW
from tests.hardening.c.faults import receiver
from tests.hardening.c.faults.support import laboratory


def state(lab, work):
    return lab.observe(work).db["deliveries"][work.id,]["state"]


def test_gate_backlog_left_by_crash_is_received_once():
    """첫 건 접수 직후에 죽어도 남은 대기 건은 한 번씩 접수되고 첫 건은 다시 안 간다."""
    with laboratory() as (lab, _):
        works = [lab.enqueue() for _ in range(3)]
        stop = lab.run(NOW, works, "after_receipt")
        assert stop.reached is not None, stop.stderr
        assert sorted(state(lab, w) for w in works) == ["QUEUED", "QUEUED", "SENDING"]
        for delay in (1, 60, 3600):
            run = lab.run(NOW + timedelta(seconds=delay), works)
            assert run.returncode == 0, run.stderr
            assert "worker job error" not in run.stderr
        counts = [len(receiver.receipts(lab.receiver, str(w.id))) for w in works]
        assert counts == [1, 1, 1]
        assert sorted(state(lab, w) for w in works) == [
            "ACCEPTED",
            "ACCEPTED",
            "UNKNOWN",
        ]
