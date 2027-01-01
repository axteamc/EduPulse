"""D1 장애 복구 시연과 C2.1 시험이 공유하는 발송 중단 fixture."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from modules.delivery.worker import LEASE_SECONDS, claim, expire_leases

from .mock_sinks import MockSink


@dataclass(frozen=True)
class InterruptedDelivery:
    """접수 직후 워커 중단 및 임대 만료 복구 결과."""

    delivery_id: UUID
    attempt_no: int
    provider_ref: str | None
    expired_count: int


def simulate_crash_after_accept(
    *,
    sink: MockSink,
    channel: str,
    target_ref: str,
    body: str,
    approval_hash: str,
    claim_at: datetime,
    accepted_at_provider: bool = True,
) -> InterruptedDelivery:
    """선점 후 외부 호출 단계에서 프로세스가 중단되어 60초 임대 만료로 UNKNOWN이 되는 흐름을 재현한다.

    - accepted_at_provider=True: 외부 수신기가 이미 접수한 뒤 DB 반영 전 중단(재전송 금지 대상).
    - accepted_at_provider=False: 네트워크 타임아웃 등으로 외부 접수 여부를 알 수 없는 중단.
    """
    attempt = claim(now=claim_at)
    if attempt is None:
        raise RuntimeError("expected a QUEUED delivery to claim")

    provider_ref: str | None = None
    if accepted_at_provider:
        provider_ref = sink.accept(
            {
                "deliveryId": str(attempt.delivery_id),
                "channel": channel,
                "targetRef": target_ref,
                "body": body,
                "approvalHash": approval_hash,
            }
        )

    expired = expire_leases(now=claim_at + timedelta(seconds=LEASE_SECONDS))
    return InterruptedDelivery(
        delivery_id=attempt.delivery_id,
        attempt_no=attempt.attempt_no,
        provider_ref=provider_ref,
        expired_count=expired,
    )
