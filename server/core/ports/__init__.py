"""Module registration. Only production exports may pass deployment readiness."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from importlib import import_module
from types import ModuleType
from typing import Protocol
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Connection, text

from . import a, b, c
from .digest import approval_digest as approval_digest


@dataclass(frozen=True)
class Actor:
    id: UUID
    orgId: str | None
    role: str


@dataclass(frozen=True)
class Scope:
    actor: Actor
    orgId: str
    requestId: UUID

    def __post_init__(self) -> None:
        if self.actor.role != "ADMIN" and self.actor.orgId != self.orgId:
            raise HTTPException(404, "NOT_FOUND")


class Clock(Protocol):
    def now(self) -> datetime: ...


@dataclass(frozen=True)
class Window:
    batchId: str
    weekStart: str
    courseId: str | None


def lock_report(tx: Connection, scope: Scope, id: UUID, version: int) -> Mapping:
    row = (
        tx.execute(
            text("""SELECT * FROM reports WHERE org_id=:org AND id=:id FOR UPDATE"""),
            {"org": scope.orgId, "id": id},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "NOT_FOUND")
    if row["version"] != version:
        raise HTTPException(409, "VERSION_CONFLICT")
    return row


REGISTRY = {"A": a, "B": b, "C": c}


def require_ready(modules: Mapping[str, object]) -> None:
    if modules.keys() != REGISTRY.keys():
        raise RuntimeError("missing or unknown module")
    for role, spec in REGISTRY.items():
        module = modules[role]
        if (
            type(module) is not ModuleType
            or module.__name__ != spec.SOURCE
            or module is not import_module(spec.SOURCE)
        ):
            raise RuntimeError(f"unverified module: {role}")
        for name in spec.EXPORTS:
            fn = getattr(module, name, None)
            if not callable(fn) or not getattr(fn, "__module__", "").startswith(
                spec.SOURCE.rsplit(".", 1)[0] + "."
            ):
                raise RuntimeError(f"unverified dependency: {role}.{name}")


def production_modules() -> dict[str, ModuleType]:
    try:
        modules = {role: import_module(spec.SOURCE) for role, spec in REGISTRY.items()}
    except ImportError as exc:
        raise RuntimeError("incomplete production assembly") from exc
    require_ready(modules)
    return modules
