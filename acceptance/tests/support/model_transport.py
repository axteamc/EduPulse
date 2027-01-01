"""C 발송 여정에서만 쓰는 합성 모델 응답. 네트워크 전송 없이 요청과 응답 지문을 남긴다."""

import hashlib
import json
import httpx
import pytest

CHAT = dict(
    PROVIDER="chat",
    NAME="localllm",
    MODEL="muse-glimmer-1.5",
    API_KEY="secret-marker",
    ENDPOINT="https://model.test:8443/v1/chat/completions",
    ALLOWED_HOSTS="other, model.test",
)


def configure(monkeypatch, **changes):
    for name, value in (CHAT | changes).items():
        monkeypatch.setenv("LLM_" + name, value)


def response_digest(choice):
    """워커의 세 문자열 직렬화와 대조할 지문만 남긴다."""
    if choice["finish_reason"] != "stop":
        return None
    try:
        payload = json.loads(choice["message"]["content"])
        if not isinstance(payload, dict) or set(payload) != {
            "summary",
            "observation",
            "action",
        }:
            return None
        if not all(isinstance(value, str) for value in payload.values()):
            return None
        normalized = json.dumps(
            {key: value.strip() for key, value in payload.items()},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(normalized.encode()).hexdigest()
    except (ValueError, TypeError, RecursionError):
        return None


def template_of(safe):
    """입력 모양으로 정한 템플릿 이름. 서버의 modules/generation/prompt.py와 같다."""
    # 서명을 확인한 기존 합성 요청에는 JSON이 아닌 일반 문자열도 있다.
    try:
        facts = json.loads(safe)
    except json.JSONDecodeError:
        return "chat-v1"
    if not isinstance(facts, dict) or "scope" not in facts:
        return "chat-v1"
    if facts["scope"] == "personal" and "support" in facts:
        return "support-v1"
    return "weekly-v1" if "trend" in facts else "chat-v1"


@pytest.fixture
def transport(monkeypatch):
    configure(monkeypatch, MAX_TOKENS="700")
    events = []

    def install(kind):
        assert kind == "ok"

        def send(self, request):
            raw = json.loads(request.content)
            assert [row["role"] for row in raw["messages"]] == ["system", "user"]
            safe = raw["messages"][1]["content"]
            template = template_of(safe)
            choice = {
                "finish_reason": "stop",
                "message": {
                    "role": "assistant",
                    "content": json.dumps(
                        {
                            "summary": "활동이 보입니다.",
                            "observation": "참여하셨습니다.",
                            "action": "복습해 보세요.",
                        }
                    ),
                },
            }
            events.append(
                dict(
                    allowed=True,
                    inferred=True,
                    reason="OK",
                    model=raw["model"],
                    template=template,
                    prompt_digest=hashlib.sha256(
                        f"{template}\n{safe}".encode()
                    ).hexdigest(),
                    response_digest=response_digest(choice),
                    temperature=raw["temperature"],
                    limit=raw["max_tokens"],
                    think="low",
                    ms=0,
                    tokens_in=42,
                    tokens_out=17,
                    runtime={"model": raw["model"], "digest": "a" * 64},
                )
            )
            return httpx.Response(
                200,
                json={
                    "choices": [choice],
                    "usage": {"prompt_tokens": 42, "completion_tokens": 17},
                },
            )

        monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)

    return install, events
