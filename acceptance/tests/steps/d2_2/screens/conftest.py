import time

import pytest
from tests.steps.d2_2.school import School
from tests.support.orgs import rows
from tests.steps.w3.conftest import desk, idle_worker, org  # noqa: F401


@pytest.fixture
def school(org):  # noqa: F811
    """확인할 차시가 있는 강의, 고른 차시가 없는 강의, 차시 정보가 없는 강의."""
    made = School(org).course("JAVA", "SELECTED", "Java 객체지향 기초")
    made.course("SQL", "NONE_SELECTED", "SQL 입문").course("OLD", "NO_LESSON_INFO")
    made.save()
    # 배경 작업자가 질문을 분류하는 쓰기가 화면의 쓰기로 보이지 않게 끝나기를 기다린다.
    until = time.monotonic() + 20
    query = "SELECT count(*) FROM question_labels WHERE org_id=%s"
    while rows(query, org.id) != [(len(made.questions),)]:
        assert time.monotonic() < until, "질문 분류가 끝나지 않았다"
        time.sleep(0.2)
    return made


@pytest.fixture(autouse=True)
def classified():
    """이 시험이 남긴 질문의 분류가 다음 시험의 쓰기로 보이지 않게 끝나기를 기다린다."""
    yield
    until = time.monotonic() + 20
    query = """SELECT count(*) FROM questions q JOIN batches b
        ON b.org_id=q.org_id AND b.id=q.batch_id WHERE b.state='SUCCEEDED'
        AND NOT EXISTS (SELECT 1 FROM question_labels l WHERE l.org_id=q.org_id
            AND l.batch_id=q.batch_id AND l.question_id=q.question_id)"""
    while rows(query) != [(0,)]:
        assert time.monotonic() < until, "질문 분류가 끝나지 않았다"
        time.sleep(0.2)


@pytest.fixture
def clean_console(page):
    """정상 흐름의 콘솔 오류."""
    found = []
    page.on("console", lambda m: found.append(m.text) if m.type == "error" else None)
    yield found
    assert found == []
