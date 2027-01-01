"""설정은 환경변수 한 곳에서 읽는다. 로컬 모드에서만 개발용 기본값을 허용한다."""

import os
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit
from functools import cache

LOCAL_DB = "postgresql+psycopg://d0_api:local-api-only@db/edupulse_d0"
LOCAL_OWNER_DB = "postgresql+psycopg://postgres:local-owner-only@db/edupulse_d0"
LOCAL_CURSOR_SECRET = "local-cursor-secret-not-for-production"
MIN_SECRET = 32
# demo는 합성 자료 공개 시연용이다. 모의 모델과 발송 차단은 local과 같고,
# 접속값·비밀값은 기본값 없이 반드시 받는다.
RUN_MODES = ("local", "demo")
LOCAL_UPLOADS = "/tmp/edupulse-uploads"


@dataclass(frozen=True)
class Settings:
    mode: str
    database_url: str
    cursor_secret: bytes
    upload_dir: str
    owner_database_url: str = ""


def load() -> Settings:
    mode = os.environ.get("D0_MODE", "")
    local = mode == "local"
    database_url = os.environ.get("DATABASE_URL") or (LOCAL_DB if local else "")
    owner_database_url = os.environ.get("BENCH_OWNER_DATABASE_URL") or (
        LOCAL_OWNER_DB if local else ""
    )
    secret = os.environ.get("CURSOR_SECRET") or (LOCAL_CURSOR_SECRET if local else "")
    if not database_url:
        raise RuntimeError("DATABASE_URL is required outside local mode")
    if not local and (secret == LOCAL_CURSOR_SECRET or len(secret) < MIN_SECRET):
        raise RuntimeError(f"CURSOR_SECRET of {MIN_SECRET}+ chars is required")
    upload_dir = os.environ.get("UPLOAD_DIR") or (LOCAL_UPLOADS if local else "")
    if not upload_dir:
        raise RuntimeError("UPLOAD_DIR is required outside local mode")
    return Settings(mode, database_url, secret.encode(), upload_dir, owner_database_url)


@cache
def settings() -> Settings:
    return load()


@dataclass(frozen=True)
class LlmSettings:
    name: str
    model: str
    endpoint: str
    api_key: str = field(repr=False)
    price_in: Decimal | None
    price_out: Decimal | None
    max_tokens: int
    schema_pattern: bool


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(name)
    return value


def _price(name: str) -> Decimal | None:
    raw = os.getenv(name, "").strip()
    if not raw:
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation:
        value = None
    if value is not None:
        # llm_call_logs.price_in/out numeric(18,8)에 반올림 없이 저장한다.
        if value.is_finite() and 0 <= value < 10**10:
            price = value.quantize(Decimal("0.00000001"))
            if price == value:
                return price
    raise RuntimeError(name)


def _endpoint() -> str:
    url = _required("LLM_ENDPOINT")
    hosts = {v.strip().lower() for v in _required("LLM_ALLOWED_HOSTS").split(",")}
    try:
        parsed = urlsplit(url)
        allowed = (
            parsed.scheme == "https"
            and parsed.hostname is not None
            and parsed.hostname in hosts
            and parsed.username is None
            and parsed.port != 0
            and not any(c in url for c in "?#\\")
            and url.isprintable()
            and " " not in url
        )
    except ValueError:
        allowed = False
    if not allowed:
        raise RuntimeError("LLM_ENDPOINT")
    return url


def llm_settings() -> LlmSettings | None:
    provider = os.getenv("LLM_PROVIDER", "")
    if provider in ("", "mock") and os.getenv("D0_MODE") in RUN_MODES:
        return None
    if provider != "chat":
        raise RuntimeError("LLM_PROVIDER")
    try:
        limit = int(os.getenv("LLM_MAX_TOKENS", "400"))
    except ValueError:
        limit = 0
    if limit <= 0:
        raise RuntimeError("LLM_MAX_TOKENS")
    key = _required("LLM_API_KEY")
    if not key.isascii() or not key.isprintable():
        raise RuntimeError("LLM_API_KEY")
    return LlmSettings(
        _required("LLM_NAME"),
        _required("LLM_MODEL"),
        _endpoint(),
        key,
        _price("LLM_PRICE_IN"),
        _price("LLM_PRICE_OUT"),
        limit,
        os.getenv("LLM_SCHEMA_PATTERN") == "1",
    )
