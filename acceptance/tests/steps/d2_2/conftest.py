import pytest

# 화면 시험 컨테이너에는 서버 코드가 없어 fixture 안에서 가져온다.


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def quiet(request):
    """분당 제한 기록을 비우고, 다른 시험이 남긴 생성·발송 작업을 먼저 끝낸다."""
    if "screens" not in request.node.path.parts:
        from tests.support.world import reset

        reset()


@pytest.fixture
def world(client):
    from tests.support.world import World

    return World(client)
