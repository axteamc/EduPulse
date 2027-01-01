# 공통 기반과 담당별 연결

C 담당분과 공통 부품은 참조 구현을 이식함. 기준 커밋은 `f72928c`다. 기존 D0 개발 환경과 CI를 유지한다. A·B는 자신의 배정 범위에서 구현한다. 이식본의 검증 기록을 팀 앱의 통과 근거로 사용하지 않는다.

## 개발 시작

규칙 설치 후 앱에서 “작업 시작”을 입력한다. 설치된 규칙의 base에서 담당 계약과 명세 기준을 읽고 배정 Step별로 개발산출물/명세에 기록한다. 계약 또는 권한이 맞지 않으면 임의로 우회하지 않고 담당자에게 알린다.

- A는 server/modules/ingest와 analytics에 생산자를 구현한다. 분석 포트는 core/ports/a.py에 있다. 홈과 지원 대상은 latest_week, overview, studies, latest_studies와 State, Study를 사용한다. 이력에서는 ingest.masking.hide_contacts를 사용한다.
- B는 server/modules/generation과 reports에 생산자를 구현한다. 보고서 포트는 core/ports/b.py에 있다. 홈에서 reports.drafts.count_pending을 사용한다. 교차 모듈 호출은 server/assembled.py와 server/worker.py를 확인한다.
- 웹은 web에서 `npm ci` 후 `npm run check`로 확인한다. web/shared에 공통 HTTP, 오류·목록·세션 보조, UI와 홈·학습자·발송·이력에서 함께 쓰는 응답 타입과 조회 부품이 있다. A는 web/features/analytics/pages.ts, B는 web/features/reports/pages.ts에서 web/app/rolePages.tsx의 Pages에 맞춰 완성한 화면만 이름으로 내보낸다. 연결 전에는 준비 중으로 표시한다. 보고서 상세는 slot으로 발송과 이력을 연결한다.

## 실행 구분

기본 compose.yaml은 D0용이다. `python tools/check.py all`의 대상은 server와 tests다. 발송 문안·연습 수신 경계도 여기에 포함된다. 다음 명령은 저장소 루트에서 실행한다.

~~~sh
node --test acceptance/tests/steps/w1/session.test.mjs acceptance/tests/steps/c2_2/monitoring.test.mjs
docker compose -f compose.integration.yaml config -q
~~~

통합 구성은 A·B 실제 모듈이 있어야 한다. 기본 환경과 다른 새 프로젝트 이름, 비어 있는 볼륨과 전용 포트를 사용한다. 합성 계정과 로컬 대역 전용이다. server/assembled.py를 통합 API 진입점으로 사용하고 DB 초기화 때 002~005, 합성 시드, 앱 권한, 006 순서를 지킨다. 운영 DB에 적용하지 않는다.

acceptance/tests는 담당 간 연결을 확인하는 시험이다. 통합 컨테이너는 이 폴더를 /app/tests에 마운트한다. 각 파일을 새 DB로 분리한다. 시연·브라우저·복구·출시 시험에는 각각 별도 설정과 실행기가 필요하다. 기본 CI가 이를 실행하지 않는다. 기존 제출·시연 절차와 목표 환경의 일치 여부는 전환 시 재확인한다. 이 PR에서 출시나 실발송을 수행하지 않는다.
