"""DB 연결. 커밋은 요청·작업 경계의 `with transaction()` 블록 끝 한 곳에서 한다."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Connection, create_engine

from .settings import settings

engine = create_engine(settings().database_url, pool_pre_ping=True)


@contextmanager
def transaction() -> Iterator[Connection]:
    """블록이 끝나면 커밋하고, 예외가 나면 롤백한 뒤 다시 던진다."""
    with engine.begin() as tx:
        yield tx


@contextmanager
def read() -> Iterator[Connection]:
    """조회 전용 연결. 블록 끝에서 롤백된다."""
    with engine.connect() as db:
        yield db
