"""C 포트. 라우터·수신처 검증을 내보낸다."""

from uuid import UUID

from core.ports import Scope
from fastapi import APIRouter

from .recipients import resolve as _resolve
from .support import Learner as Learner
from .support import counts as support_counts
from .support import learner as support_learner


def resolve(scope: Scope, id: UUID | str, version: int) -> dict:
    return _resolve(scope, id, version)


__all__ = [
    "Learner",
    "resolve",
    "router",
    "support_counts",
    "support_learner",
    "worker",
]


def router() -> APIRouter:
    from .api import routes

    return routes


def worker() -> int:
    from .worker import run_pending

    return run_pending()
