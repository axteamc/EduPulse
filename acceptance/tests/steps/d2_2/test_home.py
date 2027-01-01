"""홈 API: T1 선별과 선별 없음, T2 상태 합치기, T3 승인 대기 수, G1 배정, G2 역할과 기관."""

from uuid import uuid4

import pytest

from tests.support.assignments import Caller, execute, no_effects, teacher, without_id
from tests.steps.d2_2.school import WEEK, School
from tests.support.http import assert_contract, assert_error
from tests.support.orgs import make_org
from tests.support.reports import add_recipient, add_report

STATES = [
    "SELECTED",
    "NONE_SELECTED",
    "SMALL_SAMPLE",
    "SHORT_OBSERVATION",
    "NO_LESSON_INFO",
    "NO_DATA",
]


def caller(client, org, name=None):
    return Caller(client, org.id, name or org.requester)


def home(who):
    """읽기만 하고 계약대로 답하는지 함께 본다."""
    with no_effects():
        got = who.get("/home")
    assert got.status_code == 200, got.text
    assert_contract(got, "home")
    return got.json()


# T1


def test_t1_selected_lesson_is_named(client):
    school = School().course("JAVA", "SELECTED", "Java 객체지향 기초")
    school.course("SQL", "NONE_SELECTED").save()
    got = caller(client, school.org).get("/home")
    assert not any(user in got.text for _, _, _, user, _ in school.events)
    assert "생성자는 언제" not in got.text
    assert home(caller(client, school.org)) == {
        "weekStart": WEEK,
        "batchId": school.batch,
        "source": "SIMULATED",
        "state": "SELECTED",
        "selected": [
            {
                "courseId": "JAVA",
                "courseTitle": "Java 객체지향 기초",
                "lessonId": "JAVA-L1",
                "title": "차시 1",
                "position": 1,
                "judgment": "CHECK_FIRST",
            }
        ],
        "pendingApprovals": 0,
    }


def test_t1_selected_matches_the_lesson_report(client):
    school = School()
    for key in ("WEB", "JAVA"):
        school.course(key, "SELECTED")
    school.save()
    who = caller(client, school.org)
    body = home(who)
    assert [(x["courseId"], x["position"]) for x in body["selected"]] == [
        ("JAVA", 1),
        ("WEB", 1),
    ]
    for found in body["selected"]:
        report = who.get(
            "/analytics/lessons",
            batchId=body["batchId"],
            weekStart=body["weekStart"],
            courseId=found["courseId"],
        ).json()
        chosen = [x for x in report["items"] if x["judgment"]]
        assert [(x["lessonId"], x["judgment"]) for x in chosen] == [
            (found["lessonId"], found["judgment"])
        ]


def test_t1_normal_courses_are_not_named(client):
    school = School().course("JAVA", "NONE_SELECTED").course("SQL", "NONE_SELECTED")
    body = home(caller(client, school.save().org))
    assert (body["state"], body["selected"]) == ("NONE_SELECTED", [])
    assert body["batchId"] == school.batch


# T2


@pytest.mark.parametrize("first", range(len(STATES)))
def test_t2_states_merge_in_order(client, first):
    school = School()
    for n, state in enumerate(reversed(STATES[first:])):
        school.course(f"C{n}", state)
    body = home(caller(client, school.save().org))
    assert body["state"] == STATES[first]
    assert bool(body["selected"]) == (STATES[first] == "SELECTED")


def test_t2_provided_data_without_lessons(client):
    school = School().course("PY", "NO_LESSON_INFO").save(source="PROVIDED")
    body = home(caller(client, school.org))
    assert (body["state"], body["source"]) == ("NO_LESSON_INFO", "PROVIDED")
    assert body["weekStart"] == WEEK


def test_t2_without_a_batch_or_a_full_week(client):
    empty = School()
    nothing = {"weekStart": None, "batchId": None, "source": None, "state": "NO_DATA"}
    rest = {"selected": [], "pendingApprovals": 0}
    assert home(caller(client, empty.org)) == nothing | rest
    # 실패하거나 처리 중인 배치는 고르지 않는다.
    School(empty.org).save(state="FAILED")
    waiting = School(empty.org).save(state="QUEUED", source=None)
    assert home(caller(client, empty.org)) == nothing | rest
    # 원본 파일이 없는 대기 배치를 다른 시험의 적재 워커에 남기지 않는다.
    execute("DELETE FROM batches WHERE id=%s", waiting.batch)
    short = School(empty.org).course("K1", "NO_LESSON_INFO")
    short.save(start="2025-02-25", until="2025-03-03")  # 화요일부터 6일
    known = {"batchId": short.batch, "source": "SIMULATED"}
    assert home(caller(client, empty.org)) == nothing | known | rest


def test_t2_latest_batch_and_last_full_week(client):
    org = make_org()
    School(org).course("K1", "NONE_SELECTED").save(created="2025-03-05 09:00+09")
    older = School(org).course("K1", "NO_LESSON_INFO")
    older.save(created="2025-03-04 09:00+09", until="2025-03-10")
    assert home(caller(client, org))["state"] == "NONE_SELECTED"
    # 수요일에 끝난 자료는 그 앞에서 끝난 주까지만 본다.
    late = School(org).course("K1", "NO_LESSON_INFO")
    late.save(created="2025-03-06 09:00+09", until="2025-03-05")
    body = home(caller(client, org))
    assert (body["batchId"], body["weekStart"]) == (late.batch, WEEK)


def test_t2_week_in_progress_is_not_used(client, monkeypatch):
    from datetime import datetime

    from app import clock
    from tests.steps.d2_2.school import KST

    school = School().course("K1", "NO_LESSON_INFO").save(until="2025-03-10")
    # 3월 3일 월요일 0시 직전에는 2월 24일 주가 아직 끝나지 않았다.
    for at, week in (
        (datetime(2025, 3, 2, 23, 59, tzinfo=KST), "2025-02-17"),
        (datetime(2025, 3, 3, 0, 0, tzinfo=KST), WEEK),
    ):
        monkeypatch.setattr(clock, "CLOCK", clock.FixedClock(at))
        assert home(caller(client, school.org))["weekStart"] == week


# T3


def test_t3_pending_count_matches_the_whole_list(client):
    school = School().course("K1", "NO_LESSON_INFO").course("K2", "NO_LESSON_INFO")
    org = school.save().org
    for n in range(33):
        add_report(
            org,
            school.batch,
            add_recipient(org, f"메일 {n}"),
            status="PENDING",
            week=("2025-02-24", "2025-02-17")[n % 2],
            course=("K1", "K2", None)[n % 3],
        )
    add_report(org, school.batch, add_recipient(org, "초안"), week=WEEK)
    _, mine = teacher(org, "K1")
    for name, expected in ((org.requester, 33), (org.approver, 33), (mine, 11)):
        who = caller(client, org, name)
        seen, cursor = 0, None
        while True:
            more = {"cursor": cursor} if cursor else {}
            page = who.get("/reports", status="PENDING", **more).json()
            seen, cursor = seen + len(page["items"]), page["nextCursor"]
            if cursor is None:
                break
        assert home(who)["pendingApprovals"] == seen == expected


# G1


def test_g1_only_assigned_courses_are_seen(client):
    school = School().course("JAVA", "SELECTED", "Java 심화")
    school.course("SQL", "NONE_SELECTED").course("WEB", "SELECTED").save()
    org = school.org
    java = home(caller(client, org, teacher(org, "JAVA")[1]))
    assert [x["courseId"] for x in java["selected"]] == ["JAVA"]
    who = caller(client, org, teacher(org, "SQL")[1])
    assert home(who)["state"] == "NONE_SELECTED"
    hidden = who.get("/home").text
    assert "JAVA" not in hidden and "WEB" not in hidden and "Java 심화" not in hidden
    # 배정이 없거나 배치에 없는 강의면 자료 없음이고 다른 강의를 드러내지 않는다.
    for courses in ((), ("GONE",)):
        body = home(caller(client, org, teacher(org, *courses)[1]))
        assert (body["state"], body["selected"]) == ("NO_DATA", [])
        assert (body["batchId"], body["weekStart"]) == (school.batch, WEEK)


def test_g1_ended_assignment_is_not_used(client):
    from tests.support.assignments import assign, today

    school = School().course("JAVA", "SELECTED").course("SQL", "NONE_SELECTED").save()
    account, name = teacher(school.org, "SQL")
    assign(school.org, account, "JAVA", end=today())
    assert home(caller(client, school.org, name))["state"] == "NONE_SELECTED"


# G2


def test_g2_roles_and_other_organizations(client):
    school = School().course("JAVA", "SELECTED").save()
    other = make_org()
    who = caller(client, school.org)
    boss = caller(client, school.org, school.org.approver)
    assert home(boss)["state"] == "SELECTED"
    admin = Caller(client, school.org.id, "admin")
    stranger = Caller(client, school.org.id, other.requester)
    nowhere = Caller(client, "T" + uuid4().hex[:10], other.requester)
    with no_effects():
        assert_error(admin.get("/home"), 403, "FORBIDDEN")
        refused, missing = stranger.get("/home"), nowhere.get("/home")
        assert_error(refused, 404, "NOT_FOUND")
        assert without_id(refused) == without_id(missing)
        bare = client.get(who.base + "/home")
        assert_error(bare, 401, "INVALID_TOKEN")
