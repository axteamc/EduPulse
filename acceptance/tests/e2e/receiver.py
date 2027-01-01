"""로컬 접수 원장"""

import time

import psycopg
from core.ports import production_modules
from modules.delivery.adapters import AdapterResult
from modules.delivery.worker import run_pending
from modules.generation.questions import run_pending as run_questions
from worker import run_generations
from worker import run_pending as ingest

from tests.support.effects import OWNER_DB


class Receiver:
    def send(self, payload):
        with psycopg.connect(OWNER_DB) as db:
            db.execute(
                "INSERT INTO receipts VALUES (%s,%s,%s)",
                (payload.delivery_id, payload.channel, payload.approval_hash),
            )
        if payload.channel == "EMAIL":
            raise TimeoutError
        return AdapterResult(
            "ACCEPTED", provider_ref="local-" + str(payload.delivery_id)
        )


if __name__ == "__main__":
    production_modules()
    with psycopg.connect(OWNER_DB) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS receipts (delivery_id uuid, channel text, digest text)"
        )
    while True:
        ingest()
        run_generations()
        run_questions()
        run_pending(adapters={"EMAIL": Receiver(), "SLACK": Receiver()})
        time.sleep(0.25)
