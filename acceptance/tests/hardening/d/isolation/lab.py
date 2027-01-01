from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import psycopg
import pytest
from app import db
from fastapi.testclient import TestClient
from modules.delivery.adapters import LocalBlockedAdapter
from modules.generation import provider
from modules.generation.chat_provider import ChatLlmProvider
from psycopg import sql
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from tests.hardening.c.faults.support import isolated_database, libpq
from tests.support import effects, orgs, reports
from tests.support.http import LOGIN, PASSWORD, assert_contract, assert_error


@contextmanager
def laboratory(app):
    with isolated_database() as (owner, api), pytest.MonkeyPatch.context() as patch:
        url = libpq(owner)
        patch.setattr(db, "engine", create_engine(api, poolclass=NullPool))
        for module in (orgs, reports):
            patch.setattr(module, "OWNER_DB", url)
        with psycopg.connect(effects.OWNER_DB) as source, psycopg.connect(url) as dest:
            hashed = source.execute(
                "SELECT password_hash FROM accounts WHERE email='r1@example.test'"
            ).fetchone()[0]
            dest.execute("INSERT INTO organizations VALUES ('O1','O1')")
            for user, org, role in [
                ("r1", "O1", "REQUESTER"),
                ("admin", None, "ADMIN"),
            ]:
                account = uuid4()
                dest.execute(
                    "INSERT INTO accounts VALUES (%s,%s,%s,%s,%s,true)",
                    (account, org, user + "@example.test", hashed, role),
                )
                if role == "REQUESTER":
                    dest.execute(orgs.ASSIGN_ORG, (org, uuid4(), account))
        calls = Mock(side_effect=AssertionError("unexpected external call"))
        for cls in (
            provider.HttpLlmProvider,
            ChatLlmProvider,
            provider.MockLlmProvider,
        ):
            patch.setattr(cls, "generate", calls)
        patch.setattr(LocalBlockedAdapter, "send", calls)
        with TestClient(app) as client:
            yield SimpleNamespace(client=client, url=url, calls=calls, patch=patch)


def changes(name):
    if name == "sample":
        return {}
    if name == "upload":
        return {"batches": 1}
    if name == "generate":
        return {"generations": 1}
    delta = {"reports": int(name == "clone"), "report_audit_logs": 1}
    if name in {"send", "retry", "reconcile"}:
        delta["deliveries"] = int(name == "send")
    return delta


def neighbors(lab, url, tables):
    org = url.split("/orgs/")[1].split("/")[0]
    query = sql.SQL(
        "SELECT md5(string_agg(t::text, '|' ORDER BY t::text)) FROM {} t WHERE org_id<>%s"
    )
    with psycopg.connect(lab.url) as owner:
        return {
            table: owner.execute(query.format(sql.Identifier(table)), (org,)).fetchone()
            for table in tables
        }


def request(lab, method, url, status, name, headers=None, **kwargs):
    before = effects.snapshot(lab.url)
    h = dict(headers or {})
    write = method != "GET" and name != "login"
    if write:
        h["Idempotency-Key"] = str(uuid4())
    if write and status < 300:
        delta = changes(name)
        other = neighbors(lab, url, delta)
    res = lab.client.request(method, url, headers=h, **kwargs)
    assert res.status_code == status, (
        name,
        status,
        res.status_code,
        res.json().get("code"),
    )
    if name != "sample":
        assert_contract(res, name)
    if status >= 400:
        code = {
            401: "INVALID_CREDENTIALS" if name == "login" else "INVALID_TOKEN",
            403: "FORBIDDEN",
            404: "NOT_FOUND",
        }[status]
        assert_error(res, status, code)
    after = effects.snapshot(lab.url)
    if status >= 400 or not write:
        assert before == after, name
    else:
        assert other == neighbors(lab, url, delta)
        changed = {
            k: after[k][0] - before[k][0] for k in after if before[k] != after[k]
        }
        assert changed == dict(delta, commands=1), name
        assert orgs.rows(
            "SELECT response_code FROM commands WHERE request_key=%s",
            h["Idempotency-Key"],
        ) == [(status,)]
    assert lab.calls.call_count == 0
    return {k: v for k, v in res.json().items() if k != "requestId"}


def login(lab, user):
    data = {"email": user + "@example.test", "password": PASSWORD}
    session = request(lab, "POST", LOGIN, 200, "login", json=data)
    return {"Authorization": "Bearer " + session["accessToken"]}, session["account"]
