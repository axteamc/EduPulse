"""목록 커서. 종류·기관·필터·마지막 정렬 키를 HMAC으로 서명한다(API 공통 규약).

다른 조건으로 재사용하거나 변조하면 422 INVALID_CURSOR다.
"""

import base64
import hashlib
import hmac
import json

from .errors import DomainError
from .settings import settings


def _sign(payload: bytes) -> str:
    digest = hmac.new(settings().cursor_secret, payload, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def _context(kind: str, org: str, filters: dict) -> list:
    return [kind, org, sorted(filters.items())]


def encode(kind: str, org: str, filters: dict, last: list) -> str:
    payload = json.dumps(
        [_context(kind, org, filters), last],
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode()
    head = base64.urlsafe_b64encode(payload).decode().rstrip("=")
    return f"{head}.{_sign(payload)}"


def decode(token: str, kind: str, org: str, filters: dict) -> list:
    invalid = DomainError(422, "INVALID_CURSOR", "cursor")
    head, dot, sig = token.partition(".")
    if not dot:
        raise invalid
    if not (head.isascii() and sig.isascii()):
        raise invalid
    try:
        padded = head + "=" * (-len(head) % 4)
        payload = base64.urlsafe_b64decode(padded.encode())
        canonical = base64.urlsafe_b64encode(payload).decode().rstrip("=") == head
    except ValueError:
        raise invalid from None
    if not canonical or not hmac.compare_digest(sig.encode(), _sign(payload).encode()):
        raise invalid
    context, last = json.loads(payload)
    expected = json.loads(json.dumps(_context(kind, org, filters), default=str))
    if context != expected or not isinstance(last, list):
        raise invalid
    return last
