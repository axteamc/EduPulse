# 06. 기능·API 정의서 — EduPulse AI (v1.0)

[OpenAPI 3.1](../contracts/openapi.yaml)은 요청·응답 필드의 자료형, 필수 여부, null 허용, 열거값과 상태 코드를 정의한다. 본 문서는 호출 순서와 업무 규칙을 정의한다. [요구사항](02_요구사항_정의서.md) · [DB](05_ERD_및_DB설계서.md)

## 공통 규약

- 기본 URL은 /api/v1이다. 아래 /auth/login, /me 외의 경로 앞에 **/orgs/{orgId}**를 붙인다. 예를 들어 /api/v1/orgs/O1/reports다. M의 기관 선택지는 운영 구성에서 제공한다. R=REQUESTER, P=APPROVER, M=ADMIN이다.
- 로그인만 공개한다. 나머지는 Authorization 헤더에 Bearer JWT를 사용한다. 제안 기준은 RS256 허용 목록, 서명·iss·aud·sub·exp·nbf 검증, 15분 만료, 메모리 보관, 만료 시 재로그인이다. 로그아웃은 클라이언트 토큰 폐기이며 즉시 서버 폐기가 필요한 경우 계정을 비활성화한다. [JWT 검증 원칙](https://www.rfc-editor.org/rfc/rfc8725.html#section-3.1)
- HTTPS, UTF-8 JSON, camelCase, 날짜 YYYY-MM-DD, 시각은 오프셋 필수 RFC3339로 받고 UTC Z로 반환한다. 외부 키는 문자열, 내부 ID·요청 키는 UUID다. Upload만 multipart/form-data다. 추가 본문 필드는 거부한다. nullable 필드도 required이면 null을 명시한다.
- 표에서 ?는 선택 쿼리다. Page 응답에는 items와 nextCursor가 있다. 모든 목록에 cursor와 limit(기본 30, 1~100)을 허용한다. nextCursor=null은 끝이다. 필터·기관·정렬 마지막 키를 서명해 커서에 넣고 다른 조건 재사용은 422다. 변경 중인 목록은 새로고침으로 다시 읽는다.
- 배치·호출·감사는 생성/시작/기록 시각 역순, 리포트는 갱신 역순, 동률 ID 오름차순(감사는 reportId 후 version 역순). 진단은 행·코드·필드순, 수신처와 강좌는 ID순, 위험은 요구사항 §4를 따른다. 시간 조회는 [from,until), 최대 90일이다.
- 로그인 외 모든 POST/PATCH에 Idempotency-Key UUID를 보낸다. 인증과 기관 범위를 먼저 재검사한다. 같은 계정·키·경로·정규 요청값은 24시간 동일 성공 코드와 참조를 반환한다. 파일은 바이트 해시와 메타데이터로 비교한다. 키는 같고 내용이 다르면 409, 선행 요청 처리 중이면 409 후 같은 키로 재조회한다. 업무 쓰기와 성공 응답 저장은 한 트랜잭션이다. 만료 이후에도 발송 유일 제약은 유지한다.
- 모든 응답에 X-Request-Id UUID를 내려준다. 멱등 명령은 요청 키를 추적 ID로 사용하고 나머지는 서버에서 발급한다. 비동기 작업은 최초 요청 ID를 로그에 연결한다. 로그인은 계정과 IP 조합당 1분 5회 실패, 생성은 직원당 1분 10회 초과 시 429와 Retry-After 초를 반환한다.

## 엔드포인트

|메서드와 상대 경로|기능|역할|본문|쿼리|성공|
|---|---|---|---|---|---|
|POST /auth/login|로그인|공개|Login|—|200 Session|
|GET /me|계정 확인|RPM|—|—|200 Account|
|POST /batches|적재 요청|R|Upload|—|202 Ticket|
|GET /batches|배치 목록|RPM|—|state?|200 BatchPage|
|GET /batches/{batchId}|작업 상태|RPM|—|—|200 Batch|
|GET /batches/{batchId}/quality|품질 요약|RPM|—|—|200 Quality|
|GET /batches/{batchId}/issues|행별 진단|RM|—|code?|200 IssuePage|
|GET /analytics/weekly|주간 카드|RPM|—|batchId, weekStart, courseId?|200 Summary|
|GET /analytics/courses|강좌별 지표|RPM|—|batchId, weekStart|200 CoursePage|
|GET /analytics/risks|위험 후보|RPM|—|batchId, weekStart, courseId?, band?, stalled?|200 RiskPage|
|GET /recipients|수신처|RPM|—|userId?|200 RecipientPage|
|POST /generations|초안 요청|R|Generate|—|202 Ticket|
|GET /generations/{generationId}|생성 상태|RPM|—|—|200 Generation|
|GET /reports|검토 목록|RPM|—|status?, weekStart?|200 ReportPage|
|GET /reports/{reportId}|본문과 근거|RPM|—|—|200 Report|
|PATCH /reports/{reportId}|편집|RP|Edit|—|200 Change|
|POST /reports/{reportId}/submit|제출|R|Version|—|200 Change|
|POST /reports/{reportId}/approve|승인|P|Version|—|200 Change|
|POST /reports/{reportId}/reject|반려|P|Reject|—|200 Change|
|POST /reports/{reportId}/clone|반려본 복제|R|Version|—|201 Change|
|POST /reports/{reportId}/send|발송 접수|P|Version|—|202 Queued|
|GET /deliveries/{deliveryId}|발송 결과|RPM|—|—|200 Delivery|
|POST /deliveries/{deliveryId}/retry|확정 실패 재시도|P|Version|—|202 Queued|
|POST /deliveries/{deliveryId}/reconcile|불명 결과 대사|M|Reconcile|—|200 Change|
|GET /audit|감사 이력|RPM|—|from, until, reportId?|200 AuditPage|
|GET /llm-calls|모델 호출|M|—|from, until, generationId?|200 CallPage|
|GET /llm-usage|비용 합계|M|—|from, until|200 Usage|

## 주요 흐름

### 적재와 분석

1. Upload의 file, from, until, unit을 전송한다. 크기와 기본 형식 검증 후 202 Ticket.id=batchId다. 동일 지문의 진행 중·성공 작업도 기존 ID를 반환한다. 파일 검사에서 뒤늦게 발견된 오류는 Batch.errorCode로 전달한다.
2. 배치·생성 작업은 2초 간격으로 조회한다. 60초 후에는 자동 조회를 중단하고 수동 갱신을 제공한다. QUEUED→RUNNING→SUCCEEDED 또는 FAILED이며 대기 만료는 작업 취소가 아니다. 실패 사유 예시는 INVALID_CSV, ORG_MISMATCH, NO_VALID_ROWS, JOB_EXPIRED, MODEL_TIMEOUT, MODEL_INVALID, MODEL_ERROR, REPORT_EXISTS다.
3. 품질·진단·분석은 성공 배치만 허용한다. Quality.recovered는 하나 이상 복구된 채택 행, excluded는 eligible=false인 채택 행 수, issues는 코드별 고유 행 수다. 격리 원문은 반환하지 않는다.
4. courses는 E 이전에 관측된 강좌를 반환한다. risks의 band와 stalled는 AND 조건이다. Summary.shortWindow는 E 직전 수집 기간이 14일 미만이면 참이다. 대상이 없는 범위는 200과 빈 목록 또는 0/null 집계다.

### 생성과 검토

- recipients의 userId 생략은 기관 수신처만, 지정은 일치하는 개인만 조회한다. available은 동의·활성·철회 여부로 판단한다. Generate의 courseId=null은 기관 전체 범위다. 개인 여부는 서버가 수신처에서 결정한다.
- Ticket.id=generationId → Generation.reportId → Report 순으로 조회한다. Report.facts는 편집 불가이며 서버는 Edit.body만 반영한다. body는 공백 제외 내용이 있어야 한다. 검토 목록은 status=PENDING으로 조회한다.
- 상태 전이 요청의 version은 **현재 Report.version**이다. DRAFT는 작성자, PENDING은 P만 편집한다. 제출·복제는 원작성자만 가능하다. 반려는 1~500자 사유가 필수다. 복제는 새 ID와 버전 1을 반환한다. 같은 반려본에 활성 후속본이 있으면 409다.

### 발송과 복구

1. 승인 화면에서 새로 읽은 version으로 send를 호출한다. 성공은 202 Queued이며 status는 APPROVED다. 같은 키 재전송은 원 응답을 반환한다. 새 키로 이미 발송 행이 있는 보고서를 보내면 409다. 단계별 업무 오류는 키 재생과 버전 검사 후 판정한다. 상태 변경 명령은 인증→기관→역할/소유자→키 재생→버전→상태 순으로 검사한다.
2. deliveryId로 조회한다. QUEUED→SENDING→ACCEPTED/FAILED/UNKNOWN. ACCEPTED에서만 리포트가 SENT다. 시도 중에는 리포트 버전을 올리지 않는다. 최종 결과와 재등록은 각각 버전을 올린다. 재시도 전에는 리포트를 다시 조회한다.
3. FAILED는 사업자의 명시적 미접수 또는 호출 전 실패다. P의 retry만 허용하고 3회 소진 시 차단한다. 네트워크 타임아웃이나 접수 후 기록 실패는 UNKNOWN이다. 자동 재시도하지 않는다.
4. M은 제공자 이력과 대조한 뒤 reconcile로 증빙 번호와 판정을 기록한다. ACCEPTED라면 evidenceRef가 제공자 접수 번호이고 확인 시각에 SENT가 된다. FAILED라면 미접수 확인 번호를 감사 사유에 남기고 P가 재시도할 수 있다. 확인 자료가 없으면 UNKNOWN을 유지한다. 동일 건 대사 경합은 한 건만 성공한다.

## 오류 계약

|HTTP|code 예시와 우선 처리|
|---|---|
|400|INVALID_STATE, REPORT_LOCKED, RECIPIENT_UNAVAILABLE, RETRY_EXHAUSTED. 버전이 맞지만 업무 상태가 불허|
|401|INVALID_CREDENTIALS, INVALID_TOKEN. 로그인 실패 원인을 계정 존재별로 나누지 않음|
|403|FORBIDDEN. 같은 기관의 역할 또는 작성자 권한 불충족|
|404|NOT_FOUND. 타 기관과 없는 ID의 응답 형식을 동일하게 유지|
|409|VERSION_CONFLICT, KEY_REUSED, IN_PROGRESS, REPORT_EXISTS, DELIVERY_EXISTS, RECIPIENT_CHANGED. 최신본·처리 상태 확인|
|413 / 415|FILE_TOO_LARGE / UNSUPPORTED_MEDIA. CSV 크기와 전송 형식 확인|
|422|INVALID_INPUT, INVALID_CURSOR, INCOMPLETE_WEEK, BATCH_NOT_READY, INVALID_CONTENT. 필드 수정 또는 작업 완료 대기|
|429 / 500|RATE_LIMITED / INTERNAL_ERROR. 요청 ID 기록, 처리 여부 확인 뒤 같은 키로 재개|

## 요청·응답 예시

**POST /api/v1/orgs/O1/generations** — R이 기관 수신처로 요청한다. 응답은 202 Ticket이다.

```json
{"batchId":"10000000-0000-4000-8000-000000000001","weekStart":"2025-02-17","courseId":null,"recipientId":"20000000-0000-4000-8000-000000000001","recipientVersion":1}
```
```json
{"id":"30000000-0000-4000-8000-000000000001"}
```

**POST /api/v1/orgs/O1/reports/40000000-0000-4000-8000-000000000001/send** — v1 생성, v2 제출, v3 승인 후 P가 요청한다. 응답은 202 Queued다.

```json
{"version":3}
```
```json
{"reportId":"40000000-0000-4000-8000-000000000001","version":4,"status":"APPROVED","deliveryId":"50000000-0000-4000-8000-000000000001"}
```

**GET /api/v1/orgs/O1/deliveries/50000000-0000-4000-8000-000000000001** — 200 Delivery. 이 시점에 리포트를 다시 조회하면 SENT v5다.

```json
{"id":"50000000-0000-4000-8000-000000000001","reportId":"40000000-0000-4000-8000-000000000001","state":"ACCEPTED","createdAt":"2025-02-24T01:00:00Z","acceptedAt":"2025-02-24T01:00:02Z","providerRef":"mock-1","errorCode":null,"attempts":[{"attemptNo":1,"startedAt":"2025-02-24T01:00:01Z","endedAt":"2025-02-24T01:00:02Z","outcome":"ACCEPTED","errorCode":null}]}
```

**P가 일치하는 버전의 검토 대기본을 발송한 경우** — 400 Error. 큐와 외부 접수는 모두 0건이다.

```json
{"code":"INVALID_STATE","message":"승인된 리포트만 발송할 수 있습니다.","requestId":"60000000-0000-4000-8000-000000000001","field":null}
```
