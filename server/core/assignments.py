"""강의 배정. 요청마다 DB에서 읽으므로 배정을 바꾸면 다음 요청부터 적용된다."""

from dataclasses import dataclass
from datetime import timedelta, timezone

from app import clock
from sqlalchemy import Connection, text

from .ports import Scope

KST = timezone(timedelta(hours=9))
# 종료일 당일부터 무효다.
_ACTIVE = text(
    """SELECT course_id FROM course_assignments
    WHERE org_id=:org AND account_id=:actor AND start_on<=:today
    AND (end_on IS NULL OR :today<end_on)"""
)


@dataclass(frozen=True)
class Reach:
    """볼 수 있는 강의. None이면 기관 전체다."""

    courses: frozenset[str] | None

    @property
    def whole(self) -> bool:
        return self.courses is None

    def allows(self, course: str | None) -> bool:
        """강의가 없는(기관 단위) 자료는 기관 전체를 볼 때만 허용한다."""
        return self.courses is None or course in self.courses

    def sql(self) -> list[str] | None:
        """SQL 배열 조건에 넣을 값. null이면 거르지 않는다."""
        return None if self.courses is None else sorted(self.courses)


def reach(db: Connection, scope: Scope) -> Reach:
    if scope.actor.role != "REQUESTER":
        return Reach(None)
    found = db.scalars(
        _ACTIVE,
        {
            "org": scope.orgId,
            "actor": scope.actor.id,
            "today": clock.now().astimezone(KST).date(),
        },
    ).all()
    return Reach(None if None in found else frozenset(found))
