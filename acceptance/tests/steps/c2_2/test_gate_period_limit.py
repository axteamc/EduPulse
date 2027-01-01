"""C2.2 max-period check using offset-equivalent bounds and fractional seconds."""

from tests.steps.c2_2.test_c2_2 import BASE
from tests.steps.c2_2.test_c2_2 import client as _client
from tests.support.http import assert_contract, assert_error, auth

client = _client


def test_gate_ninety_days_compares_exact_fractional_offsets(client):
    headers = auth(client, "admin")
    url = f"{BASE}/O1/llm-usage"
    start = "2026-07-01T09:00:00.0000002+09:00"
    for end in (
        "2026-09-29T00:00:00.00000020Z",
        "2026-09-29T00:00:00.00000019Z",
    ):
        response = client.get(
            url, headers=headers, params={"from": start, "until": end}
        )
        assert response.status_code == 200, response.text
        assert_contract(response, "usage")

    for end in (
        "2026-09-29T00:00:00.00000021Z",
        "2026-06-30T23:59:59.99999999Z",
    ):
        response = client.get(
            url, headers=headers, params={"from": start, "until": end}
        )
        assert_error(response, 422, "INVALID_INPUT", "until")
        assert_contract(response, "usage")
