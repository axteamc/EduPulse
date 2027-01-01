"""README 시연용 합성 CSV를 만든다. 제공 데이터의 값은 쓰지 않는다."""

from pathlib import Path
import sys

from tests.support.events import row, to_csv

LEARNERS = 6
DAYS = ("2025-02-11", "2025-02-18", "2025-02-20")


def sample():
    return to_csv(
        [
            row(
                event_id=f"DEMO-{day}-{n}",
                user_id=f"U{n}",
                session_id=f"DEMO-{day}-{n}",
                event_time=f"{day} 10:00:00",
                progress_rate=str(10 * n + 5 * i),
            )
            for i, day in enumerate(DAYS)
            for n in range(1, LEARNERS + 1)
        ]
    )


if __name__ == "__main__":
    Path(sys.argv[1]).write_bytes(sample())
