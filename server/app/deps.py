"""라우터 공통 의존성: 기관 범위(Scope), 강의 배정, 목록 limit."""

from collections.abc import Callable
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, Query, Request
from sqlalchemy import text

from core.assignments import Reach, reach
from core.ports import Scope

from .auth import principal
from .db import read
from .errors import DomainError

Limit = Annotated[int, Query(ge=1, le=100)]
CourseId = Annotated[str | None, Query(min_length=1, max_length=128)]


def org_scope(*roles: str) -> Callable[..., Scope]:
    """인증(401) → 기관(404) → 역할(403) 순서로 검사해 Scope를 만든다.

    경로 orgId는 토큰의 기관과 대조하는 데만 쓴다. 타 기관과 없는 기관은 같은 404다.
    """
    allowed = frozenset(roles)

    def dependency(orgId: str, request: Request) -> Scope:
        # 형식 검사도 인증 뒤에 한다. 128자를 넘는 기관 ID는 있을 수 없으므로 없는 기관과 같은 404다.
        with read() as db:
            actor = principal(db, request)
            if len(orgId) > 128 or (actor.role != "ADMIN" and actor.orgId != orgId):
                raise DomainError(404, "NOT_FOUND")
            active = db.scalar(
                text("SELECT active FROM organizations WHERE id=:org"),
                {"org": orgId},
            )
        if not active:
            raise DomainError(404, "NOT_FOUND")
        if actor.role not in allowed:
            raise DomainError(403, "FORBIDDEN")
        return Scope(actor, orgId, UUID(request.state.request_id))

    return dependency


# 배정은 HTTP 경계에서만 본다. 워커와 내부 포트에는 적용하지 않는다.
def reach_of(scope: Scope) -> Reach:
    with read() as db:
        return reach(db, scope)


def require_course(scope: Scope, course: str | None) -> None:
    """강의를 정하지 않은 요청은 보고 담당만(403), 배정 밖 강의는 없는 강의와 같다(404)."""
    seen = reach_of(scope)
    if course is None and not seen.whole:
        raise DomainError(403, "FORBIDDEN")
    if not seen.allows(course):
        raise DomainError(404, "NOT_FOUND")


def whole_org_scope(*roles: str) -> Callable[..., Scope]:
    def dependency(scope: Annotated[Scope, Depends(org_scope(*roles))]) -> Scope:
        require_course(scope, None)
        return scope

    return dependency


def course_scope(*roles: str) -> Callable[..., Scope]:
    def dependency(
        scope: Annotated[Scope, Depends(org_scope(*roles))], courseId: CourseId = None
    ) -> Scope:
        require_course(scope, courseId)
        return scope

    return dependency


_COURSE_OF = {
    "report": text(
        """SELECT g.course_id FROM reports r
        JOIN generations g ON g.org_id=r.org_id AND g.id=r.generation_id
        WHERE r.org_id=:org AND r.id=:id"""
    ),
    "generation": text(
        "SELECT course_id FROM generations WHERE org_id=:org AND id=:id"
    ),
    "delivery": text(
        """SELECT g.course_id FROM deliveries d
        JOIN reports r ON r.org_id=d.org_id AND r.id=d.report_id
        JOIN generations g ON g.org_id=r.org_id AND g.id=r.generation_id
        WHERE d.org_id=:org AND d.id=:id"""
    ),
}


def _require_linked(
    scope: Scope, kind: Literal["report", "generation", "delivery"], key: UUID
) -> Scope:
    """연결된 강의가 배정 밖이면 없는 ID와 같은 404다."""
    with read() as db:
        seen = reach(db, scope)
        if not seen.whole:
            row = db.execute(_COURSE_OF[kind], {"org": scope.orgId, "id": key}).first()
            if row is None or not seen.allows(row.course_id):
                raise DomainError(404, "NOT_FOUND")
    return scope


def report_scope(*roles: str) -> Callable[..., Scope]:
    def dependency(
        reportId: UUID, scope: Annotated[Scope, Depends(org_scope(*roles))]
    ) -> Scope:
        return _require_linked(scope, "report", reportId)

    return dependency


def report_filter_scope(*roles: str) -> Callable[..., Scope]:
    """목록을 리포트 하나로 거르는 선택 항목 reportId를 검사한다."""

    def dependency(
        scope: Annotated[Scope, Depends(org_scope(*roles))],
        reportId: UUID | None = None,
    ) -> Scope:
        return _require_linked(scope, "report", reportId) if reportId else scope

    return dependency


def generation_scope(*roles: str) -> Callable[..., Scope]:
    def dependency(
        generationId: UUID, scope: Annotated[Scope, Depends(org_scope(*roles))]
    ) -> Scope:
        return _require_linked(scope, "generation", generationId)

    return dependency


def delivery_scope(*roles: str) -> Callable[..., Scope]:
    def dependency(
        deliveryId: UUID, scope: Annotated[Scope, Depends(org_scope(*roles))]
    ) -> Scope:
        return _require_linked(scope, "delivery", deliveryId)

    return dependency
