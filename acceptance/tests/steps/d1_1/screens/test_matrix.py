import pytest

from tests.e2e.journeys import run_journeys


@pytest.fixture(scope="module")
def matrix(browser):
    import os

    return run_journeys(os.environ["CANDIDATE_SHA"], browser=browser)


def test_t1_sent_and_isolated(matrix):
    assert matrix["sent"] == ("SENT", 5, 1)
    assert matrix["foreign"] == [404] * 4


def test_t2_rejected_revoked_and_reconciled(matrix):
    assert matrix["denied"] == ["INVALID_STATE", "RECIPIENT_UNAVAILABLE"]
    assert matrix["reconciled"] == ("SENT", 1)


def test_t3_reload_preserves_approval(matrix):
    assert matrix["before"] == matrix["after"]
    assert matrix["before"]


def test_g1_restart(matrix):
    assert matrix["prior"] == (2 if matrix["restart"] else 0)


def test_g2_real_workers(matrix):
    assert matrix["traced"] == 1


def test_g3_version(matrix):
    assert matrix["versions"] == (5, 5, 5)
