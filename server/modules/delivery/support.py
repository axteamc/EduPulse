"""학습자 지원. 유형 판정 하나를 조회, 안내문 생성, 발송 직전 확인이 함께 쓴다."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from statistics import median
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from app import cursor
from app.db import read
from core.assignments import Reach
from core.ports import Scope, Window
from sqlalchemy import Connection, text

if TYPE_CHECKING:
    from modules.analytics import exports as analytics

Kind = Literal["COURSE_PLAN", "RETURN"]
IDLE_DAYS = 7
REGULAR_DAYS = 4
RESEND_AFTER = timedelta(days=14)

_NOTICES = text(
    """SELECT coalesce(g.subject_user_id,r.user_id) AS learner,
    bool_or(g.week_start=:week AND g.state<>'FAILED' AND NOT coalesce(s.recent,false))
      AS open,
    bool_or(coalesce(s.recent,false)) AS sent
    FROM generations g
    JOIN recipients r ON r.org_id=g.org_id AND r.id=g.recipient_id
    LEFT JOIN LATERAL (
        SELECT bool_or(d.accepted_at>:since) AS recent FROM reports p
        JOIN deliveries d ON d.org_id=p.org_id AND d.report_id=p.id
        WHERE p.org_id=g.org_id AND p.generation_id=g.id
    ) s ON true
    WHERE g.org_id=:org AND g.kind='PERSONAL_COACHING'
    AND (CAST(:user AS text) IS NULL OR coalesce(g.subject_user_id,r.user_id)=:user)
    GROUP BY 1"""
)
_CONTACTS = text(
    """SELECT user_id,
    bool_or(active AND consent_at IS NOT NULL AND revoked_at IS NULL) AS usable,
    bool_and(revoked_at IS NOT NULL) AS revoked
    FROM recipients WHERE org_id=:org AND user_id IS NOT NULL AND channel='EMAIL'
    AND (CAST(:user AS text) IS NULL OR user_id=:user) GROUP BY user_id"""
)

_NOTICE = text(
    """SELECT p.subject_user_id AS learner,p.course_id AS course,
    g.facts->'support'->>'type' AS type
    FROM reports p JOIN generations g ON g.org_id=p.org_id AND g.id=p.generation_id
    WHERE p.org_id=:org AND p.id=:report"""
)
_STOPS = {"COMPLETED": "SUPPORT_COMPLETED", "ENDED": "SUPPORT_ENDED"}


@dataclass(frozen=True, slots=True)
class Judged:
    """학습자×강좌의 판정. type이 null이면 reason이 제외 사유다."""

    user: str
    course: str
    type: Kind | None
    last: date | None
    gap: int | None
    other: bool
    reason: str | None


def judge(studies: Iterable[analytics.Study], end: date) -> list[Judged]:
    """FR-13 §2의 순서대로 처음 맞는 하나를 적용한다. end는 기준 시각 E의 날짜다."""
    learners: dict[str, list[analytics.Study]] = defaultdict(list)
    for study in studies:
        learners[study.user].append(study)
    found = []
    for user, mine in learners.items():
        gaps = {s.course: _days(end, s.days[-1]) for s in mine if s.days}
        active = {course for course, gap in gaps.items() if gap < IDLE_DAYS}
        for s in mine:
            gap = gaps.get(s.course)
            other = bool(active - {s.course})
            reason = _excluded(s, gap, end)
            kind: Kind = "COURSE_PLAN" if other else "RETURN"
            last = s.days[-1] if s.days else None
            found.append(
                Judged(
                    user, s.course, None if reason else kind, last, gap, other, reason
                )
            )
    return sorted(found, key=lambda x: (x.user, x.course))


def _days(end: date, day: date) -> int:
    """E의 전날에서 뺀 일수."""
    return (end - day).days - 1


def _excluded(study: analytics.Study, gap: int | None, end: date) -> str | None:
    if study.completed:
        return "COMPLETED"
    if study.status in ("PAUSED", "ENDED"):
        return "ENDED"
    if gap is None:
        # 학습한 적이 없으면 등록일로 갓 시작한 사람을 가려낸다.
        fresh = study.enrolled and _days(end, study.enrolled) < IDLE_DAYS
        return "RECENT" if fresh else None
    if gap < IDLE_DAYS:
        return "RECENT"
    if len(study.days) >= REGULAR_DAYS:
        pairs = zip(study.days, study.days[1:], strict=False)
        if gap <= median((b - a).days for a, b in pairs) * 2:
            return "REGULAR"
    return None


def _barriers(
    db: Connection, org: str, week: date, now: datetime, user: str | None = None
) -> dict[str, str | None]:
    """학습자별로 지금 안내할 수 없는 사유. 개인 이메일이 없는 사람은 담지 않는다."""
    args = {"org": org, "user": user}
    notices = db.execute(_NOTICES, args | {"week": week, "since": now - RESEND_AFTER})
    waiting = {
        r.learner: "NOTICE_OPEN" if r.open else "NOTICE_SENT"
        for r in notices
        if r.open or r.sent
    }
    found: dict[str, str | None] = dict(waiting)
    for r in db.execute(_CONTACTS, args):
        if r.user_id not in waiting:
            missing = "CONSENT_REVOKED" if r.revoked else "NO_RECIPIENT"
            found[r.user_id] = None if r.usable else missing
    return found


@dataclass(frozen=True, slots=True)
class Learner:
    """안내문 하나의 대상. reason이 있으면 만들 수 없다."""

    evidence: dict
    reason: str | None


def learner(scope: Scope, window: Window, user: str, now: datetime) -> Learner | None:
    """대상 강좌를 합친 근거와 제외 사유. 범위에 기록이 없는 사람은 None이다."""
    from modules.analytics import exports as analytics

    rows, end = analytics.studies(scope, window, user)
    mine = [
        x
        for x in judge(rows, end)
        if window.courseId is None or x.course == window.courseId
    ]
    if not mine:
        return None
    targets = [x for x in mine if x.type]
    # 대상 강좌의 유형은 모두 같다. 가장 최근에 학습한 강좌의 값을 쓴다.
    top = max(targets or mine, key=lambda x: x.last or date.min)
    reason = top.reason
    if reason is None:
        week = end - timedelta(days=7)
        with read() as db:
            reason = _barriers(db, scope.orgId, week, now, user).get(
                user, "NO_RECIPIENT"
            )
    evidence = {
        "type": top.type,
        "lastActive": top.last and top.last.isoformat(),
        "gapDays": top.gap,
        "otherCourseActive": top.other,
    }
    return Learner(evidence, reason)


def _rows(
    scope: Scope, window: Window, now: datetime, seen: Reach
) -> list[dict[str, object]]:
    from modules.analytics import exports as analytics

    studies, end = analytics.studies(scope, window)
    with read() as db:
        barriers = _barriers(db, scope.orgId, end - timedelta(days=7), now)
    rows: list[dict[str, object]] = []
    for x in judge(studies, end):
        if window.courseId not in (None, x.course) or not seen.allows(x.course):
            continue
        reason = x.reason or barriers.get(x.user, "NO_RECIPIENT")
        rows.append(
            {
                "userId": x.user,
                "courseId": x.course,
                "type": x.type,
                "lastActive": x.last and x.last.isoformat(),
                "gapDays": x.gap,
                "otherCourseActive": x.other,
                "available": reason is None,
                "excludedReason": reason,
            }
        )
    return rows


def listed(
    scope: Scope,
    window: Window,
    seen: Reach,
    kind: Kind | None,
    available: bool | None,
    token: str | None,
    limit: int,
    now: datetime,
) -> dict:
    """학습자·강좌 순 한 쪽. 볼 수 있는 강의의 행만 남긴 뒤 쪽을 나눈다."""
    filters = asdict(window) | {"type": kind, "available": available}
    after = None
    if token is not None:
        after = cursor.decode(token, "support", scope.orgId, filters)
    rows = [
        r
        for r in _rows(scope, window, now, seen)
        if (kind is None or r["type"] == kind)
        and (available is None or r["available"] is available)
        and (after is None or [r["userId"], r["courseId"]] > after)
    ]
    more = None
    if len(rows) > limit:
        last = rows[limit - 1]
        key = [last["userId"], last["courseId"]]
        more = cursor.encode("support", scope.orgId, filters, key)
    return {"items": rows[:limit], "nextCursor": more}


def counts(scope: Scope, window: Window, now: datetime) -> dict[str, int]:
    """보고서에 넣을 인원수. 학습자 한 명을 한 번만 센다."""
    people: dict[object, tuple[object, object]] = {
        r["userId"]: (r["type"], r["available"])
        for r in _rows(scope, window, now, Reach(None))
        if r["type"]
    }
    kinds = [kind for kind, _ in people.values()]
    return {
        "coursePlan": kinds.count("COURSE_PLAN"),
        "return": kinds.count("RETURN"),
        "available": sum(bool(ready) for _, ready in people.values()),
    }


def _stop(x: Judged) -> str | None:
    """이 강좌를 더 안내하지 않을 사유. 규칙적인 학습과 갓 등록한 사람은 막지 않는다."""
    if x.gap is not None and x.gap < IDLE_DAYS:
        return _STOPS.get(x.reason or "", "SUPPORT_RETURNED")
    return _STOPS.get(x.reason or "")


def stopped(org: str, report: UUID) -> str | None:
    """발송 직전 확인. 가장 최근 성공 배치에서 안내할 까닭이 사라졌으면 오류 코드를 준다.

    이행 전 안내문은 대상이 비어 있어 보지 않고, 자료에 없는 사람은 추정하지 않는다.
    """
    with read() as db:
        notice = db.execute(_NOTICE, {"org": org, "report": report}).first()
        if notice is None or notice.learner is None:
            return None
        from modules.analytics import exports as analytics

        studies, end = analytics.latest_studies(db, org, notice.learner)
    # 최근에 학습한 강좌부터 본다.
    found = sorted(judge(studies, end), key=lambda x: x.last or date.min, reverse=True)
    if notice.course is not None:
        code = next((_stop(x) for x in found if x.course == notice.course), None)
    elif any(x.type for x in found):
        code = None
    else:
        code = next((code for x in found if (code := _stop(x))), None)
    back = any(x.gap is not None and x.gap < IDLE_DAYS for x in found)
    if code is None and notice.type == "RETURN" and back:
        return "SUPPORT_RETURNED"
    return code
