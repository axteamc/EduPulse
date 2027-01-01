"""입력표만 받는 독립 정답 계산기. DB·API·제품 코드를 부르지 않는다."""

from decimal import ROUND_HALF_UP, Decimal, localcontext

UNIT = Decimal("0.00000001")
MILLION = Decimal(1000000)


def cost(call) -> Decimal | None:
    """호출 한 건의 달러 비용. 넷 중 하나라도 모르면 모르는 값이다."""
    values = (call.tokens_in, call.tokens_out, call.price_in, call.price_out)
    if any(value is None for value in values):
        return None
    with localcontext(prec=60):
        raw = (
            call.tokens_in * call.price_in + call.tokens_out * call.price_out
        ) / MILLION
        return raw.quantize(UNIT, ROUND_HALF_UP)


def usage(calls) -> dict:
    """건별로 반올림한 비용을 더한다. 모르는 비용은 0으로 바꾸지 않고 건수로 센다."""
    costs = [cost(call) for call in calls]
    known = [value for value in costs if value is not None]
    with localcontext(prec=60):
        total = sum(known, Decimal(0))
    return {
        "calls": len(costs),
        "knownCostUsd": total,
        "unknownCostCount": len(costs) - len(known),
    }


def within(rows, start, until) -> list:
    return [row for row in rows if start <= row.at < until]


def order_calls(rows) -> list:
    """시각 역순, 동시각은 ID 오름차순."""
    by_id = sorted(rows, key=lambda row: row.id)
    return sorted(by_id, key=lambda row: row.at, reverse=True)


def order_audits(rows) -> list:
    """시각 역순, 동시각은 리포트 ID 오름차순, 같은 리포트는 버전 내림차순."""
    by_version = sorted(rows, key=lambda row: row.version, reverse=True)
    by_report = sorted(by_version, key=lambda row: row.report)
    return sorted(by_report, key=lambda row: row.at, reverse=True)
