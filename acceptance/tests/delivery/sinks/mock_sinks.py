"""C1.2 검증용 로컬 모의 수신기(이메일·Slack 분리, 장애 주입 지원)."""

from collections.abc import Callable
from dataclasses import dataclass
import threading
from typing import Protocol


class _WirePayload(Protocol):
    def to_wire(self) -> dict[str, str]: ...


@dataclass(frozen=True)
class RecordedMessage:
    """모의 수신기가 실제로 접수한 전송 건."""

    channel: str
    provider_ref: str
    wire: dict[str, object]


class MockSink:
    """스레드 안전한 채널별 로컬 모의 수신기."""

    def __init__(self, channel: str) -> None:
        self.channel = channel
        self._lock = threading.Lock()
        self._records: list[RecordedMessage] = []
        self._seq = 0

    def accept(self, wire: dict[str, object]) -> str:
        with self._lock:
            self._seq += 1
            ref = f"mock-{self.channel.lower()}-{self._seq}"
            self._records.append(
                RecordedMessage(
                    channel=self.channel,
                    provider_ref=ref,
                    wire=dict(wire),
                )
            )
            return ref

    @property
    def count(self) -> int:
        with self._lock:
            return len(self._records)

    @property
    def records(self) -> list[RecordedMessage]:
        with self._lock:
            return list(self._records)


class SinkAdapter:
    """모의 수신기를 감싸는 어댑터. 지연·중단·거절·응답 유실을 주입한다."""

    def __init__(
        self,
        sink: MockSink,
        *,
        on_before_send: Callable[[dict[str, object]], None] | None = None,
        on_after_accept: Callable[[str], None] | None = None,
        reject_code: str | None = None,
        drop_response: bool = False,
        omit_provider_ref: bool = False,
    ) -> None:
        self.sink = sink
        self.on_before_send = on_before_send
        self.on_after_accept = on_after_accept
        self.reject_code = reject_code
        self.drop_response = drop_response
        self.omit_provider_ref = omit_provider_ref

    def send(self, payload: _WirePayload) -> object:
        from modules.delivery.adapters import AdapterResult

        wire: dict[str, object] = dict(payload.to_wire())
        if self.on_before_send is not None:
            self.on_before_send(wire)
        if self.reject_code is not None:
            return AdapterResult(status="FAILED", error_code=self.reject_code)
        ref = self.sink.accept(wire)
        if self.on_after_accept is not None:
            self.on_after_accept(ref)
        if self.drop_response:
            raise TimeoutError("simulated response loss")
        if self.omit_provider_ref:
            return AdapterResult(status="ACCEPTED", provider_ref=None)
        return AdapterResult(status="ACCEPTED", provider_ref=ref)
