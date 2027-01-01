"""오류 응답 모양은 하나다(API 정의서 오류 계약, OpenAPI Error)."""

import logging
import re

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

log = logging.getLogger("edupulse")

MESSAGES = {
    "INVALID_INPUT": "입력값을 확인해 주세요.",
    "FILE_TOO_LARGE": "파일이 너무 큽니다. 50 MiB 이하의 파일을 골라 주세요.",
    "UNSUPPORTED_MEDIA": "CSV 파일을 올리는 형식으로 다시 보내 주세요.",
    "BATCH_NOT_READY": "처리가 끝난 자료만 볼 수 있습니다.",
    "INCOMPLETE_WEEK": "아직 자료가 다 모이지 않은 주입니다. 다른 주를 골라 주세요.",
    "INVALID_CONTENT": "허용되지 않은 내용이 포함되어 있습니다. 본문을 수정해 주세요.",
    "INVALID_CURSOR": "목록을 처음부터 다시 불러와 주세요.",
    "INVALID_TOKEN": "다시 로그인해 주세요.",
    "INVALID_CREDENTIALS": "이메일 또는 비밀번호가 맞지 않습니다.",
    "ACCOUNT_PENDING": "관리자 승인을 기다리는 계정입니다.",
    "EMAIL_EXISTS": "이미 가입했거나 승인을 기다리는 이메일입니다.",
    "FORBIDDEN": "이 작업을 할 권한이 없습니다.",
    "NOT_FOUND": "대상을 찾을 수 없습니다.",
    "METHOD_NOT_ALLOWED": "이 주소에서 지원하지 않는 요청입니다.",
    "RATE_LIMITED": "요청이 너무 많습니다. 잠시 뒤 다시 시도해 주세요.",
    "VERSION_CONFLICT": "다른 곳에서 먼저 바뀌었습니다. 최신본을 다시 불러와 주세요.",
    "INVALID_STATE": "현재 상태에서는 요청을 처리할 수 없습니다.",
    "REPORT_LOCKED": "승인되었거나 종료된 리포트는 수정할 수 없습니다.",
    "NO_SELECTED_LESSON": "먼저 확인할 차시가 없어 강의 개선 리포트를 만들 수 없습니다.",
    "REPORT_EXISTS": "같은 대상과 기간의 활성 리포트가 이미 있습니다.",
    "SELF_RECIPIENT": "본인이 받는 보고서는 승인할 수 없습니다. 다른 승인자에게 요청해 주세요.",
    "SUPPORT_EXCLUDED": "지금은 안내할 수 없는 학습자입니다.",
    "SUPPORT_EXISTS": "이 학습자에게는 이번 주에 진행 중인 안내가 이미 있습니다.",
    "RECIPIENT_UNAVAILABLE": "수신할 수 없는 수신처입니다.",
    "RECIPIENT_CHANGED": "수신처 정보가 바뀌었습니다. 다시 확인해 주세요.",
    "DELIVERY_EXISTS": "이미 발송이 접수된 리포트입니다.",
    "RETRY_EXHAUSTED": "재시도 횟수를 모두 사용했습니다.",
    "KEY_REUSED": "같은 요청 키로 다른 내용을 보냈습니다.",
    "IN_PROGRESS": "같은 요청을 처리하는 중입니다. 잠시 뒤 같은 키로 다시 조회해 주세요.",
    "INTERNAL_ERROR": "요청을 처리하지 못했습니다. 요청 ID로 문의해 주세요.",
    "FEATURE_UNAVAILABLE": "리포트 생성 기능을 사용할 수 없습니다.",
}


CODE = re.compile(r"[A-Z][A-Z_]{1,127}")
STATUS_CODES = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}


class DomainError(Exception):
    """업무 규칙 위반. 공통 처리기가 Error 응답으로 바꾼다."""

    def __init__(
        self,
        status: int,
        code: str,
        field: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.field = field
        self.headers = headers


def request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", ""))


def body(request: Request, code: str, field: str | None = None) -> dict:
    return {
        "code": code,
        "message": MESSAGES.get(code, code),
        "field": field,
        "requestId": request_id(request),
    }


def install(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain(request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            body(request, exc.code, exc.field), exc.status, headers=exc.headers
        )

    @app.exception_handler(HTTPException)
    async def http(request: Request, exc: HTTPException) -> JSONResponse:
        # Starlette 라우터(404·405)와 D0 코드의 HTTPException(status, "CODE")를 함께 받는다.
        code = STATUS_CODES.get(exc.status_code, "INTERNAL_ERROR")
        if isinstance(exc.detail, str) and CODE.fullmatch(exc.detail):
            code = exc.detail
        return JSONResponse(body(request, code), exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        # loc 예: ("body","version"), ("query","limit"), ("body",) 본문 전체
        errors = exc.errors()
        loc = errors[0].get("loc", ()) if errors else ()
        names = [x for x in loc[1:] if isinstance(x, str)]
        return JSONResponse(
            body(request, "INVALID_INPUT", names[-1] if names else None), 422
        )


def unexpected(request: Request, exc: Exception) -> JSONResponse:
    """처리하지 못한 예외. 응답에는 요청 ID만, 로그에는 요청 ID와 예외 종류만 남긴다."""
    log.error(
        "unhandled error request_id=%s type=%s",
        request_id(request),
        type(exc).__name__,
    )
    return JSONResponse(body(request, "INTERNAL_ERROR"), 500)
