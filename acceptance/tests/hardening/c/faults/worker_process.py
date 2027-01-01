"""CQ1 워커 자식 프로세스. 실제 run_cycle을 돌리다 지정한 지점에서 멈춰 SIGKILL을 기다린다.

바꾸는 것은 채널 어댑터와 시계뿐이다. 나머지 감싸기는 원래 함수를 그대로 부르고 멈추기만 한다.
"""

import argparse
import json
import logging
import signal
from datetime import datetime

import worker
from app import clock
from core.ports import production_modules
from modules.delivery import worker as delivery
from modules.delivery.adapters import AdapterResult
from sqlalchemy import text

from tests.hardening.c.faults import receiver


def pause(point, delivery_id):
    print(json.dumps([point, str(delivery_id)]), flush=True)
    while True:
        signal.pause()


class ReceiverAdapter:
    def __init__(self, path, stop):
        self.path = path
        self.stop = stop

    def send(self, payload):
        if self.stop == "before_receipt":
            pause(self.stop, payload.delivery_id)
        ref = receiver.accept(self.path, payload.to_wire())
        if self.stop == "after_receipt":
            pause(self.stop, payload.delivery_id)
        return AdapterResult("ACCEPTED", ref)


def pause_after(name, stop):
    """모듈 함수가 커밋까지 끝내고 값을 돌려준 직후에 멈춘다."""
    original = getattr(delivery, name)

    def wrapped(*args, **kwargs):
        result = original(*args, **kwargs)
        if result is not None:
            pause(stop, result.delivery_id)
        return result

    setattr(delivery, name, wrapped)


def pause_before_commit(action, stop):
    """마지막 쓰기인 감사까지 실행하고 트랜잭션을 연 채 멈춘다."""
    original = delivery.append_audit

    def wrapped(tx, event):
        original(tx, event)
        if event["action"] == action:
            found = tx.scalar(
                text("SELECT id FROM deliveries WHERE org_id=:org AND report_id=:id"),
                {"org": event["orgId"], "id": event["reportId"]},
            )
            pause(stop, found)

    delivery.append_audit = wrapped


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--receiver", required=True)
    parser.add_argument("--at", type=datetime.fromisoformat, required=True)
    parser.add_argument("--stop")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO)
    clock.CLOCK = clock.FixedClock(args.at)
    adapter = ReceiverAdapter(args.receiver, args.stop)
    delivery.default_adapters = lambda: {"EMAIL": adapter}
    match args.stop:
        case "claimed":
            pause_after("claim", args.stop)
        case "done":
            pause_after("dispatch", args.stop)
        case "saving":
            pause_before_commit("ACCEPTED", args.stop)
        case "expiring":
            pause_before_commit("UNKNOWN", args.stop)

    production_modules()
    for _ in range(2):
        worker.run_cycle()


if __name__ == "__main__":
    main()
