"""공통 시계. 업무 코드는 datetime.now()를 직접 부르지 않고 now()를 쓴다.

걸린 시간은 now()의 차이가 아니라 거꾸로 가지 않는 ticks()의 차이로 잰다.
"""

from datetime import UTC, datetime, timedelta
from time import monotonic

from core.ports import Clock


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    def ticks(self) -> float:
        return monotonic()


class FixedClock:
    """시험용 고정 시계. advance로 시간을 보낸다. at만 바꾸면 시스템 시각만 바뀐다."""

    def __init__(self, at: datetime) -> None:
        if at.tzinfo is None:
            raise ValueError("aware datetime required")
        self.at = at
        self.passed = timedelta()

    def now(self) -> datetime:
        return self.at

    def advance(self, **delta: float) -> None:
        self.at += timedelta(**delta)
        self.passed += timedelta(**delta)

    def ticks(self) -> float:
        return self.passed.total_seconds()


CLOCK: Clock = SystemClock()


def now() -> datetime:
    return CLOCK.now()


def ticks() -> float:
    """초 단위의 단조 시각. 두 값의 차이만 뜻이 있다."""
    return getattr(CLOCK, "ticks", monotonic)()


def iso(value: datetime | None) -> str | None:
    """응답 시각은 UTC Z 형식이다(API 공통 규약)."""
    if value is None:
        return None
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
