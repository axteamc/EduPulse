"""D3.1 시험 도우미. 임시 스키마에 이행 파일을 적용하고, 현행 계약에 v2 차이를 합친다."""

import json
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from uuid import uuid4

import psycopg
import yaml
from jsonschema import Draft202012Validator
from psycopg import sql
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012
from tests.support.effects import OWNER_DB

CONTRACTS = Path("/app/contracts")
MIGRATIONS = (
    "002_learning_context.sql",
    "003_report_kind.sql",
    "004_learner_support.sql",
    "005_account_pending.sql",
)
METHODS = {"get", "post", "patch", "put", "delete"}
BASE = "urn:merged"


def apply(db, name: str) -> None:
    db.execute((CONTRACTS / name).read_text(encoding="utf-8"))


def migrate(db) -> None:
    for name in MIGRATIONS:
        apply(db, "migrations/" + name)


@contextmanager
def scratch_schema():
    """현행 schema.sql만 적용한 임시 스키마. 앱이 쓰는 public은 건드리지 않는다."""
    name = sql.Identifier("d3_1_" + uuid4().hex)
    with psycopg.connect(OWNER_DB, autocommit=True) as db:
        db.execute(sql.SQL("CREATE SCHEMA {}").format(name))
        try:
            db.execute(sql.SQL("SET search_path TO {}").format(name))
            apply(db, "schema.sql")
            yield db
        finally:
            db.execute("ROLLBACK")
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(name))


def insert(db, table: str, **values) -> None:
    db.execute(
        sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            sql.Identifier(table),
            sql.SQL(",").join(map(sql.Identifier, values)),
            sql.SQL(",").join(sql.Placeholder() * len(values)),
        ),
        list(values.values()),
    )


def count(db, table: str) -> int:
    query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
    return db.execute(query).fetchone()[0]


def load(name: str) -> dict:
    return yaml.safe_load((CONTRACTS / name).read_text(encoding="utf-8"))


@cache
def current() -> dict:
    return load("openapi.yaml")


@cache
def changes() -> dict:
    return load("openapi-v2.yaml")


@cache
def merged() -> dict:
    """현행 문서에 차이 문서를 덮는다. 같은 호출과 스키마는 v2 쪽이 이긴다."""
    base, extra = current(), changes()
    paths = {path: dict(item) for path, item in base["paths"].items()}
    for path, item in extra["paths"].items():
        paths.setdefault(path, {}).update(item)
    schemas = base["components"]["schemas"] | extra["components"]["schemas"]
    return base | {
        "paths": paths,
        "components": base["components"] | {"schemas": schemas},
    }


def operations(spec: dict):
    for path, item in spec["paths"].items():
        for method, op in item.items():
            if method in METHODS:
                yield (method, path), op


def refs(node):
    if isinstance(node, dict):
        if isinstance(node.get("$ref"), str):
            yield node["$ref"]
        for value in node.values():
            yield from refs(value)
    elif isinstance(node, list):
        for value in node:
            yield from refs(value)


def reachable(spec: dict, name: str) -> set[str]:
    """스키마 하나에서 참조로 닿는 모든 스키마 이름."""
    seen, todo = set(), [name]
    while todo:
        here = todo.pop()
        if here not in seen:
            seen.add(here)
            found = refs(spec["components"]["schemas"][here])
            todo += [ref.rsplit("/", 1)[-1] for ref in found]
    return seen


def _absolute(node):
    if isinstance(node, dict):
        return {k: BASE + v if k == "$ref" else _absolute(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_absolute(v) for v in node]
    return node


def errors(spec: dict, name: str, value) -> list[str]:
    """값을 문서의 스키마로 검사한 오류 문장. 비어 있으면 통과."""
    contents = _absolute({"components": {"schemas": spec["components"]["schemas"]}})
    resource = Resource.from_contents(contents, default_specification=DRAFT202012)
    validator = Draft202012Validator(
        {"$ref": f"{BASE}#/components/schemas/{name}"},
        registry=Registry().with_resource(BASE, resource),
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )
    return [e.message for e in validator.iter_errors(value)]


def examples() -> dict:
    return json.loads((CONTRACTS / "examples/v2.json").read_text(encoding="utf-8"))
