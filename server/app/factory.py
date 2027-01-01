"""앱 조립. 요청 ID·오류 처리기·로그인 라우터를 공통으로 붙인다."""

import logging
from collections.abc import Iterable
from uuid import UUID, uuid4

from fastapi import APIRouter, FastAPI, Request

from . import auth, errors

WRITE_METHODS = {"POST", "PATCH"}
METHODS = WRITE_METHODS | {"GET", "HEAD", "PUT", "DELETE", "OPTIONS"}
log = logging.getLogger("uvicorn")


def create_app(routers: Iterable[APIRouter] = ()) -> FastAPI:
    app = FastAPI(openapi_url=None)
    # uvicorn의 접속 기록은 주소를 그대로 적는다. 주소에는 받은 값이 들어 있어 끄고 아래에서 따로 적는다.
    logging.getLogger("uvicorn.access").disabled = True

    @app.middleware("http")
    async def request_id(request: Request, call_next):
        # 멱등 명령은 요청 키를 추적 ID로 쓰고, 나머지는 서버가 발급한다.
        value = str(uuid4())
        if request.method in WRITE_METHODS:
            try:
                value = str(UUID(request.headers.get("Idempotency-Key", "")))
            except ValueError:
                pass
        request.state.request_id = value
        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001 - 공통 처리기: 기록 후 500으로 바꾼다
            response = errors.unexpected(request, exc)
        response.headers["X-Request-Id"] = value
        method = request.method if request.method in METHODS else "OTHER"
        log.info(
            "request method=%s status=%s request_id=%s",
            method,
            response.status_code,
            value,
        )
        return response

    errors.install(app)
    app.include_router(auth.router)
    for router in routers:
        app.include_router(router)
    return app
