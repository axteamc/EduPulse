"""홈의 승인 대기 건수는 목록에서 읽을 수 있는 문서로 한정한다."""

from tests.support.assignments import execute, no_effects, teacher
from tests.steps.d2_2.school import WEEK, School
from tests.steps.d2_2.test_home import caller, home
from tests.support.reports import add_recipient, add_report


def test_gate_pending_uses_the_same_course_as_the_inbox(client):
    """스키마가 두 강의 ID의 일치를 보장하지 않아도 목록 밖 문서를 세지 않는다."""
    school = School().course("MINE", "NO_DATA").course("OTHER", "NO_DATA").save()
    org = school.org
    report = add_report(
        org,
        school.batch,
        add_recipient(org, "합성 수신처"),
        week=WEEK,
        course="OTHER",
        status="PENDING",
    )
    assert (
        execute(
            "UPDATE reports SET course_id='MINE' WHERE org_id=%s AND id=%s",
            org.id,
            report,
        )
        == 1
    )
    who = caller(client, org, teacher(org, "MINE")[1])
    with no_effects():
        inbox = who.get("/reports", status="PENDING")
        assert inbox.status_code == 200
        assert inbox.json() == {"items": [], "nextCursor": None}
    assert home(who)["pendingApprovals"] == 0


def test_gate_home_queries_do_not_grow_per_course(client):
    """같은 상태의 강의를 더해도 홈 조회가 강의마다 DB를 다시 부르지 않는다."""
    from app.db import engine
    from sqlalchemy import event

    def queries(size):
        school = School()
        for index in range(size):
            school.course(f"C{index}", "SELECTED")
        who = caller(client, school.save().org)
        count = 0

        def track(*args):
            nonlocal count
            count += 1

        event.listen(engine, "before_cursor_execute", track)
        try:
            response = who.get("/home")
        finally:
            event.remove(engine, "before_cursor_execute", track)
        assert response.status_code == 200
        assert [x["courseId"] for x in response.json()["selected"]] == [
            f"C{i}" for i in range(size)
        ]
        return count

    one = queries(1)
    assert queries(5) == one
