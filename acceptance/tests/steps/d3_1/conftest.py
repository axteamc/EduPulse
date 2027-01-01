import pytest
from tests.steps.d3_1 import records, support
from tests.support.effects import snapshot


@pytest.fixture
def legacy():
    """현행 스키마와 기존 기록만 있는 임시 스키마. 끝나면 public이 그대로인지 본다."""
    before = snapshot()
    with support.scratch_schema() as db:
        records.base(db)
        yield db
    assert snapshot() == before


@pytest.fixture
def db(legacy):
    support.migrate(legacy)
    return legacy
