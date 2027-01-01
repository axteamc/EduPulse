"""A5.2 시험 공용: 배정을 고를 수 있는 합성 계정, 계약 대조, 맥락 파일 만들기."""

import socket
from contextlib import contextmanager
from datetime import date, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

import psycopg
from app import clock

from tests.support import orgs
from tests.support.effects import OWNER_DB, unchanged_database
from tests.support.http import auth

ALWAYS = date(2020, 1, 1)
KST = timezone(timedelta(hours=9))


def execute(query, *args):
    with psycopg.connect(OWNER_DB) as db:
        done = db.execute(query, args)
        return done.fetchall() if done.description else done.rowcount


def today() -> date:
    return clock.now().astimezone(KST).date()


def assign(org, account, course=None, start=ALWAYS, end=None) -> str:
    key = str(uuid4())
    execute(
        "INSERT INTO course_assignments VALUES (%s,%s,%s,%s,%s,%s)",
        *(org.id, key, account, course, start, end),
    )
    return key


def teacher(org, *courses) -> tuple[str, str]:
    """배정이 정해진 교육자. (계정 ID, 로그인 이름)."""
    account = str(uuid4())
    name = f"t-{account[:8]}"
    execute(orgs.COPY_ACCOUNT, account, org.id, f"{name}@example.test", "REQUESTER")
    for course in courses:
        assign(org, account, course)
    return account, name


class Caller:
    """기관 경로와 로그인을 묶은 호출자."""

    def __init__(self, client, org_id, name):
        self.client, self.base = client, f"/api/v1/orgs/{org_id}"
        self.headers = auth(client, name)

    def get(self, path, **params):
        return self.client.get(self.base + path, params=params, headers=self.headers)

    def send(self, method, path, json=None, key=None, **options):
        headers = self.headers | {"Idempotency-Key": key or str(uuid4())}
        return self.client.request(
            method, self.base + path, json=json, headers=headers, **options
        )


def without_id(response) -> dict:
    return {k: v for k, v in response.json().items() if k != "requestId"}


@contextmanager
def no_effects():
    """DB 전체(감사·호출 원장 포함)와 요청 중 네트워크 연결 시도를 검사한다."""
    calls = []
    connect = socket.socket.connect

    def guard(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and address[1] != 5432:
            calls.append(address)
            raise AssertionError("unexpected external connection")
        return connect(sock, address)

    with unchanged_database(), patch.object(socket.socket, "connect", guard):
        yield
    assert calls == []
