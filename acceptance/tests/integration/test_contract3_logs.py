"""제품 계약 3.0.0의 기록: 접속 기록에는 주소와 받은 값이 없고 추적 번호로 찾는다."""

import logging
import threading
import time

import httpx
import uvicorn
from app.factory import create_app

SECRET = "sk-live-0123456789"


def test_request_log_has_no_address():
    lines = []
    handler = logging.Handler()
    handler.emit = lambda record: lines.append(record.getMessage())
    # 실제 서버와 같은 기록 설정으로 띄운다. 접속 기록은 uvicorn이 따로 적으므로 TestClient로는 볼 수 없다.
    # 운영의 uvicorn main:app처럼 기록 설정이 먼저이고 앱을 나중에 만든다.
    server = uvicorn.Server(
        uvicorn.Config(create_app, factory=True, host="127.0.0.1", port=0)
    )
    loggers = [logging.getLogger(x) for x in ("uvicorn", "uvicorn.access")]
    for logger in loggers:
        logger.addHandler(handler)
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        end = time.monotonic() + 10
        while not server.started:
            assert time.monotonic() < end
            time.sleep(0.02)
        port = server.servers[0].sockets[0].getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        found = [
            httpx.get(f"{base}/{SECRET}", params={"cursor": SECRET}),
            httpx.request(SECRET.upper(), f"{base}/"),
        ]
    finally:
        server.should_exit = True
        thread.join(10)
        for logger in loggers:
            logger.removeHandler(handler)
    text = "\n".join(lines)
    assert SECRET not in text and SECRET.upper() not in text
    for answer, method in zip(found, ("GET", "OTHER"), strict=True):
        number = answer.headers["x-request-id"]
        line = (
            f"request method={method} status={answer.status_code} request_id={number}"
        )
        assert lines.count(line) == 1
