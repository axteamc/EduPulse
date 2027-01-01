"""G3 생성이 쌓여 있어도 발송과 적재는 생성 한 건 뒤에 처리한다."""

from tests.support.assignments import execute
from tests.steps.d2_2.backlog import Backlog


def test_g3_delivery_and_ingest_wait_for_one_generation(world, monkeypatch):
    backlog = Backlog(world)
    report = backlog.approved()
    jobs = backlog.queue(20)
    batch = backlog.ask(report)
    backlog.run(monkeypatch)
    # 적재는 바퀴의 처음이라 생성 앞이고, 발송은 생성 한 건 바로 뒤다.
    assert backlog.log[:3] == ["ingest", "generation", "delivery"]
    assert backlog.log[3:] == ["generation"] * 19
    states = execute(
        "SELECT state,count(*) FROM generations WHERE org_id=%s AND id=ANY(%s) GROUP BY 1",
        world.org.id, jobs,
    )  # fmt: skip
    assert states == [("SUCCEEDED", 20)]
    assert len(backlog.box.calls) == 1
    attempts = execute(
        """SELECT d.state,count(*) FROM deliveries d JOIN delivery_attempts a
        ON a.org_id=d.org_id AND a.delivery_id=d.id WHERE d.org_id=%s GROUP BY 1""",
        world.org.id,
    )  # fmt: skip
    assert attempts == [("ACCEPTED", 1)]
    assert execute(
        "SELECT state,error_code FROM batches WHERE org_id=%s AND id=%s",
        world.org.id, batch,
    ) == [("SUCCEEDED", None)]  # fmt: skip


def test_g3_work_asked_midway_waits_for_one_generation(world, monkeypatch):
    """생성이 도는 동안 요청해도 다음 바퀴에서 처리한다."""
    backlog = Backlog(world)
    report = backlog.approved()
    backlog.queue(5)
    import worker

    ask, asked = backlog.ask, []

    def cycle(real=worker.run_generations):
        done = real()
        if not asked:
            asked.append(ask(report))
        return done

    monkeypatch.setattr(worker, "run_generations", cycle)
    backlog.run(monkeypatch)
    assert backlog.log[:4] == ["generation", "delivery", "ingest", "generation"]
    assert backlog.log.count("generation") == 5
    assert len(backlog.box.calls) == 1


def test_g3_published_improvements_take_turns_too(monkeypatch):
    """문장만 만드는 강의 개선안도 한 바퀴에 한 건이다."""
    from modules.generation import worker as generation
    from modules.reports import exports

    left = [True, True, False]
    monkeypatch.setattr(generation, "publish_improvement", lambda: left.pop(0))
    monkeypatch.setattr(generation, "run_once", lambda **_: False)
    assert [exports.worker() for _ in range(3)] == [1, 1, 0]
