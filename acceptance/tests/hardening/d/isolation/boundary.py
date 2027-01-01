from datetime import timedelta

import psycopg
from app import auth
from app.factory import create_app
from fastapi.testclient import TestClient
from main import d0

from tests.support.http import LOGIN
from tests.support.orgs import Event, add_batch, make_org, rows

from .contract import ROLES, extract, load
from .lab import laboratory, login, request


def check_boundary():
    app = create_app()
    routes = extract(load())
    actual = {(method, r.path) for r in app.routes for method in r.methods}
    assert actual == {("GET", "/api/v1/me"), ("POST", LOGIN)}
    missing = {
        (name, r.method, r.path)
        for name, r in routes.items()
        if (r.method, r.path) not in actual
    }
    assert missing == {(name, r.method, r.path) for name, r in routes.items() if r.org}
    with laboratory(app) as lab:
        first, second = make_org(), make_org()
        add_batch(first, [Event("same", "2025-02-18 10:00")])
        request(
            lab,
            "POST",
            LOGIN,
            401,
            "login",
            json={"email": first.requester + "@example.test", "password": "wrong"},
        )
        me = "/api/v1/me"
        request(lab, "GET", me, 401, "me")
        headers = {}
        for role, user in zip(
            "RPM", (first.requester, first.approver, "admin"), strict=True
        ):
            h, account = login(lab, user)
            headers[role] = h
            uid = rows(
                "SELECT id FROM accounts WHERE email=%s", user + "@example.test"
            )[0][0]
            assert (
                account
                == request(lab, "GET", me, 200, "me", h)
                == dict(
                    id=str(uid),
                    orgId=None if role == "M" else first.id,
                    role=ROLES[role],
                )
            )
        with lab.patch.context() as patch:
            patch.setattr(auth, "TTL", timedelta(seconds=-1))
            expired, _ = login(lab, first.requester)
        request(lab, "GET", me, 401, "me", expired)
        inactive, _ = login(lab, second.requester)
        with psycopg.connect(lab.url) as db:
            db.execute(
                "UPDATE accounts SET active=false WHERE id=%s", (second.creator,)
            )
        request(lab, "GET", me, 401, "me", inactive)
        with TestClient(create_app([d0])) as client:
            lab.client = client

            def sample(role, org, status):
                return request(
                    lab,
                    "POST",
                    f"/_d0/orgs/{org}/tickets",
                    status,
                    "sample",
                    headers.get(role),
                    json=dict(userId="same", courseId="K1"),
                )

            sample(None, first.id, 401)
            assert sample("R", second.id, 404) == sample("R", "missing", 404)
            sample("P", first.id, 403)
            assert sample("R", first.id, 202)["id"]
    return missing
