"""배포 계약과 실제 응답의 격리 위반을 공통 시험기가 감지해야 한다."""

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from .contract import extract, load
from .parallel import exercise


@pytest.mark.parametrize("change", ["scheme", "path_server", "operation_server"])
def test_gate_effective_contract(change):
    spec = load()
    path = spec["paths"]["/me"]
    if change == "scheme":
        spec["components"]["securitySchemes"]["bearer"] = {
            "type": "http",
            "scheme": "basic",
        }
    else:
        target = path if change == "path_server" else path["get"]
        target["servers"] = [{"url": "/api/v2"}]
    with pytest.raises(AssertionError):
        extract(spec)
    assert len(extract(load())) == 35


@pytest.mark.parametrize("sent", [False, True])
def test_gate_foreign_report_text(monkeypatch, caplog, capfd, sent):
    """다른 기관의 합성 문구가 목록과 상세에 함께 섞여도 검출한다."""
    original = TestClient.request
    injected = []

    def mixed(client, method, url, **kwargs):
        response = original(client, method, url, **kwargs)
        if method != "GET" or "/reports" not in url or response.status_code != 200:
            return response
        content = response.json()
        for report in content.get("items", [content]):
            if (report["status"] == "SENT") == sent and "초록빛" in report["body"]:
                report["body"] += " 보랏빛 학습 기록을 살폈습니다."
                injected.append(url)
        return Response(
            200, json=content, request=response.request, headers=response.headers
        )

    with monkeypatch.context() as patch:
        patch.setattr(TestClient, "request", mixed)
        with pytest.raises(AssertionError):
            exercise(caplog, capfd)
    assert injected
