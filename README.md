# EduPulse D0 개발 환경

[C 이식 범위와 A·B 연결 방법](docs/c-integration.md)을 참고한다.

기준은 PR #5 병합본 `43c031d212de91dc35c1c76510f1df4a5e4ccac9`의 [DDL](contracts/schema.sql)과 [OpenAPI](contracts/openapi.yaml)다. D0에서 필요한 인증과 모의 명령만 실행한다. 기본 구성에서는 웹·워커·실제 업무 처리와 D2를 실행하지 않는다.

## 로컬 실행

Docker Compose v2 또는 v5에서 저장소 루트에서 실행한다. 로컬 확인 환경은 Compose 5.5.0, PostgreSQL 16.16이다. Python 3.13 컨테이너에서 FastAPI·SQLAlchemy·psycopg와 시험 도구를 설치한다. 직접 의존성은 `server/requirements.txt`, 설치 버전은 `server/requirements.lock`에 있다.

```sh
docker compose up -d --build --wait
docker compose logs db
python tools/check.py all
docker compose run --rm api sh -ec 'ruff check . && ruff format --check . && mypy main.py core'
docker compose down
```

## 검사

`python tools/check.py <Step|all|integration>` 하나로 검사한다. 기록을 남기지 않고 지금 코드와 PR 기준 커밋만 본다. 민감 파일, 기존 스키마·마이그레이션 수정, 담당 밖 경로, 시험 DB 격리, 빈 단언을 먼저 보고, Docker 안 실제 PostgreSQL에서 pytest를 돌린다. 종료 코드는 0 통과, 1 코드·시험 문제, 2 실행 환경 문제, 3 다른 담당 소유 시험만 실패다. CI(`.github/workflows/ci.yml`)가 같은 명령을 다시 실행하고, 그 결과인 `CI ok`가 완료 판정이다. 검사기 자체 시험은 `python -m pytest tools/test_check.py`다.

API는 http://127.0.0.1:18080 에서 실행한다. 포트 충돌 시 환경 변수 `D0_PORT`를 바꾼다. DB는 호스트에 공개하지 않는다. 개발용 비밀번호와 합성 자료만 사용한다. 단일 프로세스 재시작 시 JWT 키와 로그인 제한 기록이 초기화된다.

## 빈 DB 재현

기존 볼륨을 지우지 않고 사용한 적 없는 프로젝트 이름을 지정한다. 아래 명령은 API 포트를 열지 않는다.

```sh
docker compose -p d0proof01 up -d --wait db
docker compose -p d0proof01 logs db
docker compose -p d0proof01 exec -T db psql -v ON_ERROR_STOP=1 -U postgres -d edupulse_d0 -f /docker-entrypoint-initdb.d/03-seed.sql
docker compose -p d0proof01 run --build --rm api python -m pytest -q
docker compose -p d0proof01 down
```

빈 볼륨에서만 schema → schema-check(롤백) → seed → access 순서로 실행한다. 로그의 `EduPulse constraints passed`와 시드 재실행의 INSERT 0 0을 확인한다. 초기화 실패 시 DB 로그에서 원인을 확인하고 새 프로젝트 이름으로 재현한다. down은 데이터를 보존한다. API는 별도 d0_api 역할로 접속한다.

## 요청 표본

- `POST /api/v1/auth/login`에 `{"email":"r1@example.test","password":"local-demo"}`를 보낸다. O1은 r1/p1, O2는 r2/p2, 전역 관리자는 admin, 비활성은 inactive다. 모두 같은 이메일 도메인과 개발용 비밀번호를 쓴다.
- 응답의 accessToken으로 `Authorization: Bearer <token>`을 설정해 `GET /api/v1/me`를 호출한다. JWT는 실제 시계로 15분간 유효하다.
- 모의 전용 `POST /_d0/orgs/O1/tickets`에 같은 인증 헤더, `Idempotency-Key: <UUID>`, JSON `{"userId":"U1","courseId":"K1"}`을 보낸다. 202와 `{"id":"<UUID>"}`를 반환한다. 실제 작업은 등록하지 않는다.
- 같은 계정·키·경로·입력은 24시간 같은 티켓을 준다. K2로 변경하면 409, O2 경로로 변경하면 404, p1으로 요청하면 403, 무토큰이면 401이다. 두 기관 모두 U1과 K1/K2를 가진다. 합성 시드와 만료 경계 시험의 기준 시각은 2025-03-03 00:00 KST다.
