"""Shared approval serialization for B and C (PROJECT §4)."""

import hashlib
import json
from decimal import Decimal
from unicodedata import normalize


def _string(value: str) -> str:
    return normalize("NFC", value.replace("\r\n", "\n").replace("\r", "\n"))


def _canonical(value: object) -> str:
    if isinstance(value, dict):
        fields = {_string(k): v for k, v in value.items()}
        if len(fields) != len(value):
            raise ValueError("duplicate normalized key")
        return (
            "{"
            + ",".join(
                _canonical(k) + ":" + _canonical(fields[k]) for k in sorted(fields)
            )
            + "}"
        )
    if isinstance(value, list):
        return "[" + ",".join(map(_canonical, value)) + "]"
    if isinstance(value, (float, Decimal)):
        number = Decimal(str(value))
        if not number.is_finite():
            raise ValueError("invalid number")
        if not number:
            return "0"
        raw = format(number, "f")
        return raw.rstrip("0").rstrip(".") if "." in raw else raw
    return json.dumps(
        _string(value) if isinstance(value, str) else value, ensure_ascii=False
    )


def approval_digest(snapshot: dict) -> str:
    keys = {
        "body",
        "facts",
        "channel",
        "recipientId",
        "recipientVersion",
        "rendererVersion",
    }
    version = snapshot.get("rendererVersion")
    if (
        snapshot.keys() != keys
        or not isinstance(version, str)
        or not version.strip()
        or not isinstance(snapshot["facts"], dict)
        or snapshot["facts"].get("rendererVersion") != version
    ):
        raise ValueError("invalid approval snapshot")
    return hashlib.sha256(_canonical(snapshot).encode("utf-8")).hexdigest()
