"""Organization-scoped monitoring queries and keyset pagination."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app import clock, cursor
from app.errors import DomainError
from core.assignments import reach
from core.ports import Scope
from modules.ingest.masking import hide_contacts
from sqlalchemy import Connection, text

_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.(?P<fraction>[0-9]+))?(?P<offset>[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)

_AUDIT = text("""
    SELECT report_id AS "reportId", version, actor_id AS "actorId", action,
           before_status AS "beforeStatus", after_status AS "afterStatus", reason,
           recorded_at AS "recordedAt", request_id AS "requestId", body_hash AS "bodyHash"
    FROM report_audit_logs
    WHERE org_id = :org AND recorded_at >= CAST(:start AS timestamptz) AND recorded_at < CAST(:end AS timestamptz)
      AND (CAST(:filter AS uuid) IS NULL OR report_id = :filter)
      AND (CAST(:courses AS text[]) IS NULL OR EXISTS (
           SELECT 1 FROM reports x
           JOIN generations g ON g.org_id = x.org_id AND g.id = x.generation_id
           WHERE x.org_id = report_audit_logs.org_id AND x.id = report_audit_logs.report_id
             AND g.course_id = ANY(CAST(:courses AS text[]))))
      AND (CAST(:stamp AS timestamptz) IS NULL OR recorded_at < :stamp
           OR (recorded_at = :stamp AND (report_id > :id
               OR (report_id = :id AND version < :version))))
    ORDER BY recorded_at DESC, report_id, version DESC
    LIMIT :count
""")
# r.version = log.version인 기록이 그 리포트의 마지막 기록이다. 불명·소진은 거기서만 세어 리포트마다 한 번이다.
_SUMMARY = text("""
    SELECT count(*) AS records,
           count(*) FILTER (WHERE log.after_status = 'SENT') AS accepted,
           count(*) FILTER (WHERE log.action = 'REJECT') AS rejected,
           count(*) FILTER (WHERE log.action = 'RETRY') AS retried,
           count(*) FILTER (WHERE d.state = 'FAILED' AND (
               SELECT count(*) FROM delivery_attempts a
               WHERE a.org_id = d.org_id AND a.delivery_id = d.id) >= :max_attempts) AS exhausted,
           count(*) FILTER (WHERE d.state = 'UNKNOWN') AS unresolved,
           (array_agg(log.report_id ORDER BY log.recorded_at, log.report_id)
               FILTER (WHERE d.state = 'UNKNOWN'))[1] AS "unresolvedReportId"
    FROM report_audit_logs log
    LEFT JOIN reports r
      ON r.org_id = log.org_id AND r.id = log.report_id AND r.version = log.version
    LEFT JOIN deliveries d ON d.org_id = r.org_id AND d.report_id = r.id
    WHERE log.org_id = :org AND log.recorded_at >= CAST(:start AS timestamptz)
      AND log.recorded_at < CAST(:end AS timestamptz)
      AND (CAST(:filter AS uuid) IS NULL OR log.report_id = :filter)
      AND (CAST(:courses AS text[]) IS NULL OR EXISTS (
           SELECT 1 FROM reports x
           JOIN generations g ON g.org_id = x.org_id AND g.id = x.generation_id
           WHERE x.org_id = log.org_id AND x.id = log.report_id
             AND g.course_id = ANY(CAST(:courses AS text[]))))
""")
_CALLS = text("""
    SELECT id, generation_id AS "generationId", analysis_id AS "analysisId", request_id AS "requestId",
           provider, model, template_version AS "templateVersion",
           CASE WHEN analysis_id IS NULL THEN safe_input
                WHEN purged_at IS NULL THEN '' END AS "safeInput",
           CASE WHEN analysis_id IS NULL THEN safe_output END AS "safeOutput",
           purged_at AS "purgedAt",
           tokens_in AS "tokensIn", tokens_out AS "tokensOut",
           price_in AS "priceIn", price_out AS "priceOut", cost_usd AS "costUsd",
           started_at AS "startedAt", latency_ms AS "latencyMs", result, error_code AS "errorCode"
    FROM llm_call_logs
    WHERE org_id = :org AND started_at >= CAST(:start AS timestamptz) AND started_at < CAST(:end AS timestamptz)
      AND (CAST(:filter AS uuid) IS NULL OR generation_id = :filter)
      AND (CAST(:stamp AS timestamptz) IS NULL OR started_at < :stamp
           OR (started_at = :stamp AND id > :id))
    ORDER BY started_at DESC, id
    LIMIT :count
""")
_USAGE = text("""
    SELECT count(*) AS calls, coalesce(sum(cost_usd), 0) AS "knownCostUsd",
           count(*) FILTER (WHERE cost_usd IS NULL) AS "unknownCostCount"
    FROM llm_call_logs
    WHERE org_id = :org AND started_at >= CAST(:start AS timestamptz) AND started_at < CAST(:end AS timestamptz)
""")
_REPORT = text("SELECT 1 FROM reports WHERE org_id = :org AND id = :id")
_GENERATION = text("SELECT 1 FROM generations WHERE org_id = :org AND id = :id")


def _mask(text_value: str | None) -> str | None:
    return None if text_value is None else hide_contacts(text_value)


@dataclass(frozen=True, order=True)
class Instant:
    second: datetime
    fraction: str

    @classmethod
    def parse(cls, value: str, field: str) -> "Instant":
        match = _TIMESTAMP.fullmatch(value)
        if not match:
            raise DomainError(422, "INVALID_INPUT", field)
        try:
            second = datetime.fromisoformat(
                value[:19].upper() + match["offset"].upper()
            ).astimezone(UTC)
        except (OverflowError, ValueError):
            raise DomainError(422, "INVALID_INPUT", field) from None
        return cls(second, (match["fraction"] or "").rstrip("0"))

    def canonical(self) -> str:
        second = self.second.isoformat(timespec="seconds")[:19]
        fraction = f".{self.fraction}" if self.fraction else ""
        return f"{second}{fraction}Z"

    def sql_bound(self) -> datetime | str:
        # Both half-open bounds use the first stored microsecond at or after the input.
        micros = int(self.fraction[:6].ljust(6, "0")) + (len(self.fraction) > 6)
        try:
            return self.second + timedelta(microseconds=micros)
        except OverflowError:
            return "10000-01-01 00:00:00+00"


@dataclass(frozen=True)
class Period:
    start: Instant
    end: Instant

    @classmethod
    def parse(cls, start: str, end: str) -> "Period":
        first, last = Instant.parse(start, "from"), Instant.parse(end, "until")
        seconds = last.second - first.second
        maximum = timedelta(days=90)
        if last < first or (seconds, last.fraction) > (maximum, first.fraction):
            raise DomainError(422, "INVALID_INPUT", "until")
        return cls(first, last)

    def params(self, scope: Scope) -> dict:
        return {
            "org": scope.orgId,
            "start": self.start.sql_bound(),
            "end": self.end.sql_bound(),
        }


def _page(
    db: Connection,
    scope: Scope,
    period: Period,
    kind: str,
    filter_id: UUID | None,
    after: str | None,
    limit: int,
) -> dict:
    audit = kind == "audit"
    filters = {
        "from": period.start.canonical(),
        "until": period.end.canonical(),
        "id": filter_id,
    }
    params = period.params(scope) | {
        "filter": filter_id,
        "stamp": None,
        "id": None,
        "version": None,
        "count": limit + 1,
    }
    if audit:
        params["courses"] = reach(db, scope).sql()
    if after is not None:
        last = cursor.decode(after, kind, scope.orgId, filters)
        try:
            if len(last) != (3 if audit else 2):
                raise ValueError
            params["stamp"] = Instant.parse(last[0], "cursor").sql_bound()
            params["id"] = UUID(last[1])
            if audit:
                params["version"] = int(last[2])
        except (AttributeError, DomainError, TypeError, ValueError):
            raise DomainError(422, "INVALID_CURSOR", "cursor") from None

    if filter_id is not None and not db.scalar(
        _REPORT if audit else _GENERATION, {"org": scope.orgId, "id": filter_id}
    ):
        raise DomainError(404, "NOT_FOUND")

    rows = (
        db.execute(_AUDIT if audit else _CALLS, params).mappings().fetchmany(limit + 1)
    )
    stamp_column = "recordedAt" if audit else "startedAt"
    items = [
        dict(row) | {stamp_column: clock.iso(row[stamp_column])} for row in rows[:limit]
    ]
    for item in items:
        for field in ("reason",) if audit else ("safeInput", "safeOutput"):
            item[field] = _mask(item[field])
        if not audit:
            item["purgedAt"] = clock.iso(item["purgedAt"])
    token = None
    if len(rows) > limit:
        end = items[-1]
        key = (
            [end[stamp_column], end["reportId"], end["version"]]
            if audit
            else [
                end[stamp_column],
                end["id"],
            ]
        )
        token = cursor.encode(kind, scope.orgId, filters, key)
    return {"items": items, "nextCursor": token}


def history(
    db: Connection,
    scope: Scope,
    period: Period,
    report_id: UUID | None,
    after: str | None,
    limit: int,
) -> dict:
    return _page(db, scope, period, "audit", report_id, after, limit)


def summary(
    db: Connection,
    scope: Scope,
    period: Period,
    report_id: UUID | None,
    max_attempts: int,
) -> dict:
    """기간과 조건이 같은 이력 전체의 합계."""
    if report_id is not None and not db.scalar(
        _REPORT, {"org": scope.orgId, "id": report_id}
    ):
        raise DomainError(404, "NOT_FOUND")
    params = period.params(scope) | {
        "filter": report_id,
        "max_attempts": max_attempts,
        "courses": reach(db, scope).sql(),
    }
    return dict(db.execute(_SUMMARY, params).mappings().one())


def calls(
    db: Connection,
    scope: Scope,
    period: Period,
    generation_id: UUID | None,
    after: str | None,
    limit: int,
) -> dict:
    return _page(db, scope, period, "calls", generation_id, after, limit)


def usage(db: Connection, scope: Scope, period: Period) -> dict:
    return dict(db.execute(_USAGE, period.params(scope)).mappings().one())
