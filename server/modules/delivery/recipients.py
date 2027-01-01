"""C1.1 주소록 조회와 수신처 검증(resolve)."""

from uuid import UUID

from app import cursor
from app.db import read
from app.errors import DomainError
from core.ports import Scope
from sqlalchemy import Connection, text

SELECT_ONE = text(
    "SELECT id, version, user_id, channel, masked_label, active, consent_at, revoked_at "
    "FROM recipients WHERE org_id=:org AND id=:id"
)
# 계정 ID는 돌려주지 않는다. 승인자 본인인지만 답한다.
IS_OWNER = text(
    "SELECT account_id=:account FROM recipients WHERE org_id=:org AND id=:id"
)
LIST_ORG = text(
    "SELECT id, version, user_id, channel, masked_label, active, consent_at, revoked_at, "
    "account_id IS NOT NULL AS linked "
    "FROM recipients WHERE org_id=:org AND user_id IS NULL "
    "ORDER BY id ASC LIMIT :n"
)
LIST_ORG_AFTER = text(
    "SELECT id, version, user_id, channel, masked_label, active, consent_at, revoked_at, "
    "account_id IS NOT NULL AS linked "
    "FROM recipients WHERE org_id=:org AND user_id IS NULL "
    "AND id > :after ORDER BY id ASC LIMIT :n"
)
LIST_USER = text(
    "SELECT id, version, user_id, channel, masked_label, active, consent_at, revoked_at, "
    "account_id IS NOT NULL AS linked "
    "FROM recipients WHERE org_id=:org AND user_id=:user_id "
    "ORDER BY id ASC LIMIT :n"
)
LIST_USER_AFTER = text(
    "SELECT id, version, user_id, channel, masked_label, active, consent_at, revoked_at, "
    "account_id IS NOT NULL AS linked "
    "FROM recipients WHERE org_id=:org AND user_id=:user_id "
    "AND id > :after ORDER BY id ASC LIMIT :n"
)


def _available(row) -> bool:
    return bool(row.active and row.consent_at is not None and row.revoked_at is None)


def _to_recipient(row) -> dict:
    return {
        "id": str(row.id),
        "version": int(row.version),
        "userId": row.user_id,
        "channel": row.channel,
        "maskedLabel": row.masked_label,
        "available": _available(row),
    }


def list_recipients(
    db: Connection,
    scope: Scope,
    user_id: str | None,
    after: str | None,
    limit: int,
) -> dict:
    """기관용(userId 생략)과 개인용(userId 지정)을 분리해 마스킹 조회한다."""
    filters = {"userId": user_id}
    args: dict[str, object] = {"org": scope.orgId, "n": limit + 1}
    if user_id is None:
        sql = LIST_ORG
    else:
        args["user_id"] = user_id
        sql = LIST_USER
    if after is not None:
        last = cursor.decode(after, "recipients", scope.orgId, filters)
        try:
            args["after"] = UUID(last[0])
        except (IndexError, TypeError, ValueError):
            raise DomainError(422, "INVALID_CURSOR", "cursor") from None
        sql = LIST_ORG_AFTER if user_id is None else LIST_USER_AFTER
    rows = db.execute(sql, args).all()
    more = len(rows) > limit
    rows = rows[:limit]
    token = None
    if more:
        token = cursor.encode("recipients", scope.orgId, filters, [str(rows[-1].id)])
    items = [_to_recipient(r) | {"linkedAccount": r.linked} for r in rows]
    return {"items": items, "nextCursor": token}


def belongs_to(db: Connection, scope: Scope, id: UUID, account: UUID) -> bool:
    """수신처가 이 계정에 연결돼 있는가. 공용 수신처는 알 수 없으므로 거짓이다."""
    args = {"org": scope.orgId, "id": id, "account": account}
    return bool(db.scalar(IS_OWNER, args))


def resolve_in_tx(
    db: Connection,
    scope: Scope,
    id: UUID | str,
    version: int,
) -> dict:
    """수신처의 기관·버전·동의/활성 상태를 검증한다. 주소 원문은 반환하지 않는다."""
    try:
        rid = id if isinstance(id, UUID) else UUID(id)
    except ValueError:
        raise DomainError(404, "NOT_FOUND") from None
    row = db.execute(SELECT_ONE, {"org": scope.orgId, "id": rid}).first()
    if row is None:
        raise DomainError(404, "NOT_FOUND")
    if int(row.version) != version:
        raise DomainError(409, "RECIPIENT_CHANGED")
    if not _available(row):
        raise DomainError(400, "RECIPIENT_UNAVAILABLE")
    return _to_recipient(row)


def resolve(scope: Scope, id: UUID | str, version: int) -> dict:
    """C 포트: 다른 기관 404, 버전 불일치 409, 비활성·철회 400."""
    with read() as db:
        return resolve_in_tx(db, scope, id, version)
