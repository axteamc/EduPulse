"""실제 채널 대신 호출과 로컬 접수를 따로 센다."""


class Monitor:
    def __init__(self):
        self.calls = 0
        self.receipts = []

    def send(self, payload):
        from modules.delivery.adapters import AdapterResult

        self.calls += 1
        ref = f"local-{self.calls}"
        self.receipts.append(ref)
        return AdapterResult("ACCEPTED", ref)

    def counts(self):
        return [self.calls, len(self.receipts)]

    def bind(self):
        from modules.delivery import adapters

        def local():
            return {"EMAIL": self, "SLACK": self}

        adapters.default_adapters = local
        from modules.delivery import worker

        worker.default_adapters = local


def validate(run, observations):
    for stage in ("base", "restart", "restore"):
        if stage not in observations:
            raise ValueError("missing")
        row = observations[stage]
        if row["stage"] != stage or row["run"] != run:
            raise ValueError("stale")
        if row["send"] != [0, 0]:
            raise ValueError("send")
