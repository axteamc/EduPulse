"""D1.1 must detect invalid success bodies and same-org role bypass."""

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.integration import test_routes as routes


@pytest.mark.parametrize("status", [200, 403])
def test_gate_usage_mutation(monkeypatch, status):
    request = TestClient.request

    def mutate(self, method, url, **kwargs):
        result = request(self, method, url, **kwargs)
        if "/llm-usage" in str(url) and result.status_code == status:
            return httpx.Response(200, json={"unexpected": "synthetic"})
        return result

    monkeypatch.setattr(TestClient, "request", mutate)
    with pytest.raises(AssertionError):
        routes.test_routes()
