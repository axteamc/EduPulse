# 05. ERD 및 DB 설계서 — EduPulse AI (v1.0)

[PostgreSQL 16 전체 DDL](../contracts/schema.sql)에는 14개 테이블의 컬럼별 자료형·NULL·기본값·키·검사식·인덱스를 정의했다. 아래 그림은 관계와 주요 열을 보여준다. 세로선 두 개는 필수 한 건, 원은 0 허용, 갈래는 여러 건이다. 점선은 비식별 관계를 뜻한다.

```mermaid
erDiagram
    organizations |o..o{ accounts : membership
    accounts ||--o{ commands : submits
    organizations ||--o{ batches : owns
    accounts ||..o{ batches : uploads
    batches ||--o{ import_rows : contains
    import_rows ||--o{ data_quality_logs : flags
    import_rows ||..o| events : accepts
    organizations ||--o{ recipients : registers
    batches ||..o{ generations : supplies
    recipients ||..o{ generations : targets
    accounts ||..o{ generations : requests
    generations ||..o{ llm_call_logs : invokes
    generations ||..o{ reports : grounds
    reports |o..o{ reports : copied_from
    accounts |o..o{ reports : approves
    reports ||--o{ report_audit_logs : tracks
    accounts |o..o{ report_audit_logs : acts
    reports ||..o| deliveries : queues
    accounts ||..o{ deliveries : sends
    deliveries ||--o{ delivery_attempts : retries
    organizations {
        varchar id PK
        text name
        boolean active
    }
    accounts {
        uuid id PK
        varchar org_id FK
        text email
        text role
        boolean active
    }
    commands {
        uuid actor_id PK,FK
        uuid request_key PK
        text operation
        char input_hash
        timestamptz expires_at
    }
    batches {
        varchar org_id PK,FK
        uuid id PK
        uuid creator_id FK
        char file_hash
        date date_from
        date date_until
        text unit
        text rule_version
        text state
    }
    import_rows {
        varchar org_id PK,FK
        uuid batch_id PK,FK
        int row_no PK
        text disposition
        char row_hash
    }
    data_quality_logs {
        varchar org_id PK,FK
        uuid batch_id PK,FK
        int row_no PK,FK
        text code PK
        text field_name PK
        integerArray evidence_rows
    }
    events {
        varchar org_id PK,FK
        uuid batch_id PK,FK
        varchar event_id PK
        int row_no FK
        timestamptz event_time
        varchar event_name
        varchar user_id
        varchar course_id
        varchar session_id
        varchar device_type
        numeric progress_rate
        boolean eligible
    }
    recipients {
        varchar org_id PK,FK
        uuid id PK
        varchar user_id
        text channel
        text secret_ref
        int version
        timestamptz revoked_at
    }
    generations {
        varchar org_id PK,FK
        uuid id PK
        uuid batch_id FK
        uuid recipient_id FK
        uuid creator_id FK
        date week_start
        jsonb facts
        text metric_version
        text state
    }
    llm_call_logs {
        varchar org_id PK,FK
        uuid id PK
        uuid generation_id FK
        int tokens_in
        int tokens_out
        numeric cost_usd
        text result
    }
    reports {
        varchar org_id PK,FK
        uuid id PK
        uuid generation_id FK
        uuid parent_id FK
        uuid author_id FK
        uuid approved_by FK
        text status
        int version
        text body
        char approval_hash
    }
    report_audit_logs {
        varchar org_id PK,FK
        uuid report_id PK,FK
        int version PK
        uuid actor_id FK
        text action
        uuid request_id
    }
    deliveries {
        varchar org_id PK,FK
        uuid id PK
        uuid report_id FK
        uuid requested_by FK
        text state
        timestamptz lease_until
        text provider_ref
    }
    delivery_attempts {
        varchar org_id PK,FK
        uuid delivery_id PK,FK
        int attempt_no PK
        text outcome
        timestamptz ended_at
    }
```

## 데이터 사전

|테이블·담당|한 행이 의미하는 것과 제약|
|---|---|
|organizations · D|발급 기관 코드 한 개. CSV의 org_id와 일치해야 한다. 비활성 기관의 업무 처리 금지|
|accounts · D|직원 로그인 하나. 소문자 이메일 전역 유일, 비밀번호는 해시만 보관한다. ADMIN만 소속 null. user_id는 학습자 외부 키로 직원 ID와 다르다|
|commands · D|직원·멱등 키당 한 명령. operation과 요청 지문을 비교한다. 응답은 비밀 없는 참조와 버전만 보존한다. 로그인 제외|
|batches · A|기관별 전체 입력 한 판. source_ref는 보호된 임시 객체 위치, 종료 후 null. 성공본은 불변. 실패만 같은 식별 조합 재시도 가능|
|import_rows · A|논리 원본 행당 처분 하나. 원문 대신 지문을 둔다. 격리 조사에는 파일 해시와 행 번호로 원본을 대조한다|
|data_quality_logs · A|행·코드·필드별 한 진단. 행 전체는 *, 복구 근거는 같은 배치 번호 배열. 행 수와 로그 건수 구별|
|events · A|채택 행당 최대 한 이벤트. eligible=false는 시각 경고로 제외된 행. 강좌·학습자는 외부 식별자이며 명부가 아니다|
|recipients · C|수신 경로 하나. user_id null이면 기관, 값이 있으면 개인. channel·대상은 불변, 참조·동의 변경 시 version 증가. 주소·웹훅 원문은 저장하지 않는다|
|generations · B|생성 요청 한 번. facts는 API Facts와 동일하며 집계 후 고정한다. 개인용도 모델 입력에서 개인 키를 제거한다. 성공한 원본 리포트는 하나|
|llm_call_logs · B|호출 시도마다 하나. 시작 선기록, 종료 갱신. safe_input/output은 500자 이하 비식별 발췌. 지문은 원문 재저장 없이 대조용. 과금 정보 누락 시 비용 null|
|reports · B|검토 대상 한 건의 최신 본문. 복제는 generation_id를 공유하고 parent_id로 직전 반려본을 가리킨다. 범위·수신처별 반려 외 유일, 강좌 null도 동일하게 취급한다|
|report_audit_logs · D|리포트 버전당 한 행. 생성 전 상태와 시스템 actor는 null 가능. 본문 지문은 변경 대조용이며 옛 본문 복원 기능은 제공하지 않는다|
|deliveries · C|리포트당 한 개의 발송 의도와 최신 상태. 큐 자체로 사용한다. provider_ref는 접수 확인 번호, accepted_at은 접수 확인 시각|
|delivery_attempts · C|발송 의도별 1부터 증가하는 시도. UNKNOWN 판정 원본을 보존하며 사후 대사는 감사에 기록한다|

## 쓰기 경계와 조회

**DB가 강제하는 것** — 기관을 포함한 복합 외래 키로 다른 기관의 배치·직원·리포트 연결을 막는다. 관리자 감사 actor와 명령 주체는 전역 직원 키다. 삭제 전파 없음. UUID는 애플리케이션에서 발급한다. 이메일 대소문자 중복, 상태값 범위, 승인 메타데이터 누락, 활성 리포트 중복 및 동일 보고서 이중 큐는 DB에서도 거절한다.

**서비스가 강제하는 것** — 모든 쿼리와 조인은 org_id부터 제한한다. FK는 읽기 권한을 검사하지 않는다. 활성 역할·반려 사유 공백·복제 계보·강좌 동일성(IS NOT DISTINCT FROM)·facts 형식과 불변성·행 처분과 이벤트 일치·유효 수신처를 같은 트랜잭션에서 확인한다. 실행 계정은 스키마 소유자와 분리하고 감사에는 INSERT/SELECT만, 확정 facts 및 승인 본문에 대한 갱신은 지정 상태 전이 함수에서만 허용한다. 해당 권한 설정과 함수는 구현 범위이며 DDL에 포함되지 않는다. 비동기 요청의 request_id는 최초 명령의 request_key를 사용하고, 시스템 처리 시 관련 원 요청 ID를 이어받는다. 발송 워커는 큐 등록 감사 행에서, 생성 워커는 commands의 Ticket.id에서 이를 찾는다. 작업 만료 시간은 멱등 기록 보존 시간보다 짧다.

1. 적재 작업은 QUEUED를 한 번만 RUNNING으로 선점한다. 작업별 임시 영역에서 정제하고 rows·logs·events를 일괄 삽입한다. 성공 상태 변경과 함께 커밋한다. 품질 화면은 disposition별 count와 code별 distinct row_no로 계산한다. 세션·KPI는 원본에서 계산하고 생성 때만 동결한다.
2. 생성은 facts와 QUEUED를 함께 저장한다. 워커가 RUNNING으로 선점한 뒤 STARTED 기록을 커밋하고 외부 호출을 수행한다. 성공 시 로그 종료·원본 DRAFT·감사 v1·작업 성공을 함께 기록한다. 발행 경쟁에서 지면 별도 트랜잭션으로 호출 결과와 작업 실패를 남긴다. 중단된 RUNNING은 작업 시작 기준 대신 created_at 기준 30분 만료로 실패 처리한다. 종료 쓰기에 RUNNING 조건을 걸어 늦은 결과를 버린다.
3. 승인 시 보고서 행 잠금 → version·권한·상태 검증 → 본문·근거·채널·수신처 ID와 버전·렌더러 버전의 정규 JSON에 SHA-256 → 승인과 감사 동시 커밋. 렌더러 버전은 facts에 포함하고 승인 당시 버전으로만 렌더링한다.
4. 발송은 보고서 잠금 → 승인 지문·수신처 재검사 → deliveries 추가와 감사 커밋. 워커는 FOR UPDATE SKIP LOCKED로 큐 한 건을 선점하고 SENDING·60초 임대·시도 행을 먼저 커밋한다. 전송 직전 재검사한다. 외부 호출 중 DB 잠금을 유지하지 않는다. 응답은 report→delivery 순으로 잠그고 현재 시도 번호와 SENDING을 확인해 시도·발송·리포트·감사에 함께 반영한다.
5. 미접수 확정만 FAILED, 임대 만료·결과 유실은 UNKNOWN. 늦은 결과는 대사 증빙으로만 쓴다. 재시도는 기존 행을 재사용하고 전체 3회까지다. 제공자가 지원하면 동일 delivery ID를 중복 제거 키로 전달한다. 외부 1회 전달을 무조건 보장할 수 없다.

**마이그레이션 시험** — 빈 DB 적용 후 동일 기관·배치 이벤트 ID 중복은 실패, 타 기관의 동일 문자열은 성공, 타 기관 creator 연결은 실패, 강좌 null인 동일 활성 슬롯 두 번째 INSERT는 실패해야 한다. 실패를 각각 SAVEPOINT로 격리한다. 실제 자료를 덮지 말고 별도 DB에서 검증한다.

## 비효율 진단 명세 (FR-09~11, DDL 미반영)

[요구사항 §7·§8](02_요구사항_정의서.md)을 위한 저장 명세다. [schema.sql](../contracts/schema.sql)은 고치지 않았다. D2에서 D가 마이그레이션과 회귀를 같은 변경에 넣어 계약으로 발행한다.

**진단 결과 저장** — 진단 전용 테이블을 두지 않는다. 진단 화면은 조회 때마다 events에서 계산하고, 생성할 때 generations.facts에 동결한다. 기존 KPI와 같은 방식이다(쓰기 경계 1번). 계산은 기존 activity·courses·sessions 인덱스를 쓴다. 진단 계산이 NFR-03 성능 기준을 넘을 때만 성공 배치·주·metric_version 단위로 한 번 계산해 저장하는 별도 진단 테이블을 대안으로 검토한다. 성공 배치는 불변이라 저장값과 재계산값이 같아야 한다.

**facts 내용** — facts는 jsonb라 열 변경이 없다. 결과물 종류, 동결한 진단 값, 템플릿 칸 값을 담는다. 강의 개선 리포트의 facts에는 학습자 키와 개인 사유를 넣지 않으며 서비스의 facts 형식 검사가 이를 거부한다. 강의 개선 리포트는 course_id null로 기관당 해당 주·수신처에 한 건만 두고 §7의 ① 후보 강의만 포함한다. §8의 소표본 수치는 동결 전에 제거한다. 카드는 위험 여부와 무관하게 주간 활동자 본인의 지표만 동결한다. ④는 저장하지 않는다.

|대상|추가 안|구분|
|---|---|---|
|generations.kind|text NOT NULL, CHECK IN (ORG_SUMMARY, PERSONAL_COACHING, COURSE_IMPROVEMENT, LEARNING_CARD). 기존 행은 수신처 user_id가 null이면 ORG_SUMMARY, 값이 있으면 PERSONAL_COACHING으로 채운 뒤 NOT NULL을 건다|추가|
|reports.kind|generations.kind와 같은 값. generations의 UNIQUE와 reports의 복합 FK에 kind를 넣어 리포트와 생성 요청의 종류가 어긋나지 않게 한다. 복제본은 원본 kind를 이어받는다|추가, **기존 FK·UNIQUE 변경**|
|report_slot 유일 인덱스|(org_id, week_start, course_id, recipient_id, kind) NULLS NOT DISTINCT WHERE status<>'REJECTED'. kind를 넣지 않으면 같은 기관 수신처가 같은 주에 기관 요약과 강의 개선 리포트를 둘 다 받을 수 없다|**기존 구조 변경**|
|recipients의 kind별 허용 채널 검사|ORG_SUMMARY·COURSE_IMPROVEMENT는 user_id null 수신처(EMAIL·SLACK), PERSONAL_COACHING·LEARNING_CARD는 user_id가 있는 EMAIL 수신처만. 기존 CHECK가 개인의 EMAIL 외 채널을 막지만 kind와 수신처는 다른 테이블이므로 서비스가 생성·복제·승인·큐 등록·발송 때 같은 트랜잭션에서 검사한다. LEARNING_CARD는 생성 시 targetUserId, 이후 동결한 facts.personal.userId와 같은 기관의 수신처 user_id가 일치해야 한다|recipients 구조 변경 없음(서비스 검사 추가)|
|inbox 인덱스|검토 목록 kind 필터는 기존 inbox로 시작하고 측정 후 kind 포함 여부를 정한다|변경 없음|

**마이그레이션 시험 추가 안** — 같은 기관·주·강좌·수신처에 kind가 다른 활성 리포트 두 건은 성공, 같은 kind의 두 번째는 실패한다. 기존 행은 두 테이블의 kind 열만 채우고 기존 facts·승인 지문은 보존한다. 기존 버전은 원래 형식으로 지문을 재검증하고 조회 응답에서만 kind와 빈 진단 목록을 보완한다. 승인본의 이행 전후 지문 검증 성공, 두 테이블의 kind 누락 0건, generations와 kind가 다른 reports INSERT는 실패해야 한다.
