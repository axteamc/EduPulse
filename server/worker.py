"""작업 워커 진입점. 대기 작업을 처리하고, 없으면 잠깐 쉰 뒤 다시 본다.

시작할 때 배포 조립 준비 검사(core.ports.production_modules)를 통과해야 한다.
A(적재)·B(생성)·C(발송) 작업은 모듈별로 격리해 한 모듈의 예외가 다른 모듈을 막지 않는다.
"""

from collections.abc import Callable
import logging
import os
import time

from app.settings import RUN_MODES

if os.environ.get("D0_MODE") not in RUN_MODES:
    raise RuntimeError("Local D0 only")

from core.ports import production_modules  # noqa: E402
from modules.delivery.exports import worker as run_deliveries  # noqa: E402
from modules.generation.config import configured_provider  # noqa: E402
from modules.generation.questions import run_pending as run_questions  # noqa: E402
from modules.ingest.collector import collect  # noqa: E402
from modules.ingest.worker import run_pending  # noqa: E402
from modules.reports.exports import worker as run_generations  # noqa: E402

log = logging.getLogger("edupulse.worker")
IDLE_SECONDS = 1.0


def _jobs() -> tuple[tuple[str, Callable[[], int]], ...]:
    # 모듈 전역 이름을 매번 읽는다(시험에서 한 모듈만 바꿔 끼울 수 있게).
    return (
        ("A", lambda: collect()),
        ("A", lambda: run_pending()),
        ("B", lambda: run_generations()),
        ("B", lambda: run_questions()),
        ("C", lambda: run_deliveries()),
    )


def run_cycle() -> int:
    """세 모듈의 대기 작업을 한 바퀴 처리하고 처리 건수를 돌려준다."""
    processed = 0
    for role, job in _jobs():
        try:
            processed += job()
        except Exception as exc:  # noqa: BLE001 - 워커 최상위: 모듈별 기록 후 계속
            log.error("worker job error module=%s type=%s", role, type(exc).__name__)
    return processed


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    production_modules()  # 미완성·모의 조립이면 시작하지 않는다
    logging.getLogger("httpx").setLevel(logging.WARNING)
    configured_provider()
    while True:
        if run_cycle() == 0:
            time.sleep(IDLE_SECONDS)


if __name__ == "__main__":
    main()
