"""로컬 모의 수신기 패키지(이메일·Slack)와 장애 복구 중단 fixture."""

from .fault_fixture import InterruptedDelivery, simulate_crash_after_accept
from .mock_sinks import MockSink, RecordedMessage, SinkAdapter

__all__ = [
    "InterruptedDelivery",
    "MockSink",
    "RecordedMessage",
    "SinkAdapter",
    "simulate_crash_after_accept",
]
