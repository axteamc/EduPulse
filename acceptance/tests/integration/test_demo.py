"""시연판 전용 기능: 체험 입장, 자동 수집, 연습용 보내기."""

from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import auth, trial
from app.factory import create_app
from modules.delivery import adapters
from modules.ingest import collector
from tests.support.effects import OWNER_DB, unchanged_database

URL = "/api/v1/trial"
CODE = "synthetic-trial-code"
SIM = Path(__file__).parents[2] / "tools/sim"


@pytest.fixture
def client(monkeypatch):
    demo = replace(auth.settings(), mode="demo")
    monkeypatch.setattr(auth, "settings", lambda: demo)
    monkeypatch.setattr(trial, "recent", {})
    monkeypatch.setenv("TRIAL_CODE", CODE)
    return TestClient(create_app([trial.router]))


def enter(client, code=CODE, role="REQUESTER"):
    return client.post(URL, json={"code": code, "role": role})


@pytest.mark.parametrize("role", ["REQUESTER", "APPROVER"])
def test_trial_opens_a_working_session(client, role):
    answer = enter(client, role=role)
    assert answer.status_code == 200
    assert answer.json()["account"]["role"] == role
    headers = {"Authorization": "Bearer " + answer.json()["accessToken"]}
    me = client.get("/api/v1/me", headers=headers)
    assert (me.status_code, me.json()["role"]) == (200, role)


def test_trial_refuses_wrong_code_and_other_roles(client):
    with unchanged_database():
        assert enter(client, code="wrong").status_code == 401
        assert enter(client, code="한글 코드").status_code == 401
        assert enter(client, role="ADMIN").status_code == 422


@pytest.mark.parametrize("code", [None, "", "short"])
def test_trial_is_closed_without_a_long_code(client, monkeypatch, code):
    if code is None:
        monkeypatch.delenv("TRIAL_CODE")
    else:
        monkeypatch.setenv("TRIAL_CODE", code)
    assert enter(client, code=code or "x").status_code == 401


def test_trial_limits_guessing(client):
    codes = [enter(client, code="wrong").status_code for _ in range(trial.LIMIT)]
    assert set(codes) == {401}
    last = enter(client)
    assert last.status_code == 429
    assert int(last.headers["Retry-After"]) >= 1


def test_practice_send_only_in_demo(monkeypatch):
    monkeypatch.setenv("PRACTICE_SEND", "1")
    monkeypatch.setenv("D0_MODE", "local")
    kinds = {type(x) for x in adapters.default_adapters().values()}
    assert adapters.PracticeAdapter not in kinds
    monkeypatch.setenv("D0_MODE", "demo")
    made = adapters.default_adapters()
    assert set(made) == {"EMAIL", "SLACK"}
    result = made["EMAIL"].send(SimpleNamespace(delivery_id="d1"))
    assert (result.status, result.provider_ref) == ("ACCEPTED", "practice-d1")


def test_collector_needs_a_source(monkeypatch):
    monkeypatch.delenv("COLLECT_FROM", raising=False)
    monkeypatch.setattr(collector, "_next", 0.0)
    with unchanged_database():
        assert collector.collect() == 0


def test_collector_takes_data_without_answers():
    data = collector._make(SIM, "O1", date(2026, 6, 29))
    assert {"courses.json", "O1/events.csv"} <= set(data)
    assert not [name for name in data if "truth" in name]


def test_collector_fills_missing_orgs_once(monkeypatch, tmp_path):
    """받을 기관만 받고, 이미 받았으면 다시 받지 않는다."""
    now = collector.clock.now()
    today = now.astimezone(collector.KST).date()
    until = today - timedelta(days=today.weekday())
    asked = []
    monkeypatch.setenv("COLLECT_FROM", str(tmp_path))
    monkeypatch.setattr(collector, "_make", lambda *a: {"org": a[1]})
    monkeypatch.setattr(collector, "_put", lambda org, *a: asked.append((org, a[-1])))
    hide = "UPDATE batches SET source=NULL WHERE source='SIMULATED' RETURNING id"
    with psycopg.connect(OWNER_DB) as db:
        hidden = [x for (x,) in db.execute(hide).fetchall()]
    try:
        monkeypatch.setattr(collector, "_next", 0.0)
        count = collector.collect()
        assert count == len(asked) >= 1
        assert set(asked) <= {("O1", until), ("O2", until)}
        # 1분 안에는 다시 확인하지 않는다.
        assert collector.collect() == 0
    finally:
        with psycopg.connect(OWNER_DB) as db:
            db.execute(
                "UPDATE batches SET source='SIMULATED' WHERE id = ANY(%s)", (hidden,)
            )


def test_collected_batch_is_not_collected_again(monkeypatch):
    monkeypatch.setenv("COLLECT_FROM", str(SIM))
    monkeypatch.setattr(collector, "CONFIGS", {"O1": "demo.json"})
    before = batches()
    try:
        monkeypatch.setattr(collector, "_next", 0.0)
        first = collector.collect()
        made = batches() - before
        assert len(made) == first <= 1
        monkeypatch.setattr(collector, "_next", 0.0)
        assert collector.collect() == 0
    finally:
        with psycopg.connect(OWNER_DB) as db:
            db.execute(
                "DELETE FROM batches WHERE id = ANY(%s)", (list(batches() - before),)
            )


def batches():
    with psycopg.connect(OWNER_DB) as db:
        return {x for (x,) in db.execute("SELECT id FROM batches").fetchall()}
