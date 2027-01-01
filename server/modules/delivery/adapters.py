"""C1.2 전달 어댑터 경계(이메일·Slack).

승인된 본문과 대상 참조 이외의 필드는 외부로 전달하지 않는다.
"""

import os
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

DeliveryState = Literal["ACCEPTED", "FAILED", "UNKNOWN"]


@dataclass(frozen=True)
class DeliveryPayload:
    """외부 전달 어댑터에 넘기는 최소 페이로드."""

    delivery_id: UUID
    channel: str
    target_ref: str
    body: str
    approval_hash: str

    def to_wire(self) -> dict[str, str]:
        """승인된 본문·대상과 중복 제거 키·지문만 직렬화한다."""
        return {
            "deliveryId": str(self.delivery_id),
            "channel": self.channel,
            "targetRef": self.target_ref,
            "body": self.body,
            "approvalHash": self.approval_hash,
        }


@dataclass(frozen=True)
class AdapterResult:
    """어댑터 호출 결과. 원문 오류·비밀을 담지 않고 정규화 코드만 둔다."""

    status: DeliveryState
    provider_ref: str | None = None
    error_code: str | None = None


class DeliveryRejectedError(Exception):
    """공급자의 확정 미접수(호출 전 차단 또는 명시적 거절)."""

    def __init__(self, error_code: str = "PROVIDER_REJECTED") -> None:
        super().__init__(error_code)
        self.error_code = error_code


class DeliveryAdapter(Protocol):
    def send(self, payload: DeliveryPayload) -> AdapterResult: ...


class LocalBlockedAdapter:
    """외부 실발송이 설정되지 않은 로컬 환경의 기본 차단 어댑터."""

    def __init__(self, channel: str) -> None:
        self.channel = channel

    def send(self, payload: DeliveryPayload) -> AdapterResult:
        _ = payload
        return AdapterResult(status="FAILED", error_code="ADAPTER_NOT_CONFIGURED")


# 이 앞머리는 연습 접수만 쓴다. 사람이 적는 확인 번호로는 받지 않는다.
PRACTICE_PREFIX = "practice-"


class PracticeAdapter:
    """시연판의 연습용 받는 곳. 밖으로 아무것도 보내지 않고 받은 것으로 답한다."""

    def send(self, payload: DeliveryPayload) -> AdapterResult:
        return AdapterResult(
            status="ACCEPTED", provider_ref=f"{PRACTICE_PREFIX}{payload.delivery_id}"
        )


def practicing() -> bool:
    """지금 이 서버에서 보내면 연습 접수인가. API와 워커가 같은 설정을 본다."""
    return (
        os.environ.get("D0_MODE") == "demo" and os.environ.get("PRACTICE_SEND") == "1"
    )


def default_adapters() -> dict[str, DeliveryAdapter]:
    """기본 채널 어댑터 매핑. 로컬에서는 실발송을 차단한다."""
    if practicing():
        return {"EMAIL": PracticeAdapter(), "SLACK": PracticeAdapter()}
    return {
        "EMAIL": LocalBlockedAdapter("EMAIL"),
        "SLACK": LocalBlockedAdapter("SLACK"),
    }
