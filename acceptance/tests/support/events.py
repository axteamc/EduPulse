"""합성 학습 이벤트 CSV 생성기. 제공 데이터의 원문 행·식별자는 쓰지 않는다."""

import csv
import io
from uuid import uuid4

HEADER = [
    "event_id",
    "user_id",
    "org_id",
    "course_id",
    "session_id",
    "device_type",
    "event_name",
    "event_time",
    "progress_rate",
]


def row(org: str | None = "O1", **values: str) -> dict[str, str]:
    """기본값을 채운 한 행. 값은 모두 문자열이고, None 기관은 빈 칸이다."""
    base = {
        "event_id": "E-" + uuid4().hex[:12],
        "user_id": "U1",
        "org_id": org or "",
        "course_id": "K1",
        "session_id": "S-" + uuid4().hex[:8],
        "device_type": "pc",
        "event_name": "lesson_progress",
        "event_time": "2025-02-18 10:00:00",
        "progress_rate": "10",
    }
    return base | values


def to_csv(rows: list[dict[str, str]], header: list[str] = HEADER, bom=False) -> bytes:
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    for r in rows:
        writer.writerow([r.get(h, "") for h in header])
    data = out.getvalue().encode("utf-8")
    return (b"\xef\xbb\xbf" + data) if bom else data


def upload_form(
    content: bytes,
    start: str = "2025-02-01",
    until: str = "2025-03-01",
    unit: str = "PERCENT",
    name: str = "events.csv",
) -> dict:
    return {
        "files": {"file": (name, content, "text/csv")},
        "data": {"from": start, "until": until, "unit": unit},
    }
