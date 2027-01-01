"""생성이 쌓인 동안 요청한 발송과 적재가 언제 끝나는지 재는 상황. G3와 U6 측정이 함께 쓴다."""

import time
from dataclasses import dataclass, field

import worker
from modules.delivery import worker as delivery
from modules.generation import api as generation_api
from modules.generation import worker as generation
from modules.generation.provider import MockLlmProvider

from tests.support.assignments import execute
from tests.support.world import Mailbox, World
from tests.support.events import row, to_csv, upload_form
from tests.support.orgs import Event


class SlowModel(MockLlmProvider):
    """정한 시간만큼 기다리고 호출 순서를 남기는 모델 대역."""

    def __init__(self, delay, log):
        super().__init__()
        self.delay, self.log = delay, log

    def generate(self, safe_facts, *, timeout):
        time.sleep(self.delay)
        self.log.append("generation")
        return super().generate(safe_facts, timeout=timeout)


@dataclass
class Backlog:
    world: World
    log: list = field(default_factory=list)
    box: Mailbox = field(default_factory=Mailbox)

    def approved(self):
        self.world.save([Event("U-1", "2025-02-18 10:00")])
        return self.world.approved(
            self.world.mail(None), kind="ORG_SUMMARY", courseId=None
        )

    def queue(self, number):
        jobs = []
        for n in range(number):
            generation_api.reset_rate_limits()
            made = self.world.request(
                self.world.mail(None), kind="ORG_SUMMARY", courseId=None
            )
            assert made.status_code == 202, made.text
            jobs.append(made.json()["id"])
        return jobs

    def ask(self, report):
        """승인본 발송과 새 파일 적재를 차례로 요청한다."""
        self.world.moved(report, "send")
        content = to_csv([row(org=self.world.org.id)])
        sent = self.world.who.send("POST", "/batches", **upload_form(content))
        assert sent.status_code == 202, sent.text
        return sent.json()["id"]

    def run(self, monkeypatch, delay=0.0):
        """배포 워커 루프를 빌 때까지 돌리고 일마다 끝난 순서를 남긴다."""
        model = SlowModel(delay, self.log)
        monkeypatch.setattr(generation, "_default_provider", lambda: model)
        monkeypatch.setattr(delivery, "default_adapters", lambda: self.box.adapters)
        monkeypatch.setattr(worker, "run_questions", lambda: 0)
        for name, title in (("run_pending", "ingest"), ("run_deliveries", "delivery")):
            real = getattr(worker, name)
            monkeypatch.setattr(worker, name, self._logged(real, title))
        while worker.run_cycle():
            pass

    def _logged(self, job, title):
        def run():
            done = job()
            self.log.extend([title] * done)
            return done

        return run

    def times(self, report, batch):
        """요청부터 (시작, 끝)까지 걸린 초. 적재는 시작 시각을 저장하지 않아 끝만 잰다."""
        [(asked, started, ended)] = execute(
            """SELECT d.created_at,a.started_at,a.ended_at FROM deliveries d
            JOIN delivery_attempts a ON a.org_id=d.org_id AND a.delivery_id=d.id
            WHERE d.org_id=%s AND d.report_id=%s""",
            self.world.org.id, report["reportId"],
        )  # fmt: skip
        [(uploaded, loaded)] = execute(
            "SELECT created_at,finished_at FROM batches WHERE org_id=%s AND id=%s",
            self.world.org.id, batch,
        )  # fmt: skip
        return {
            "delivery": ((started - asked).total_seconds(), (ended - asked).total_seconds()),
            "ingest": (None, (loaded - uploaded).total_seconds()),
        }  # fmt: skip
