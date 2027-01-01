BEGIN;
CREATE ROLE d0_api LOGIN PASSWORD 'local-api-only';
GRANT SELECT ON organizations, accounts, recipients, events, commands TO d0_api;
GRANT INSERT, DELETE ON commands TO d0_api;
-- A1.1 적재 요청·작업 상태
GRANT SELECT, INSERT, UPDATE ON batches TO d0_api;
GRANT SELECT, INSERT ON import_rows, data_quality_logs TO d0_api;
GRANT INSERT ON events TO d0_api;
-- C1.1 주소록과 발송 접수
GRANT SELECT ON generations, delivery_attempts TO d0_api;
GRANT SELECT, UPDATE ON reports TO d0_api;
GRANT SELECT, INSERT ON deliveries, report_audit_logs TO d0_api;
-- C1.2 전송 워커와 장애 격리
GRANT UPDATE ON deliveries TO d0_api;
GRANT INSERT, UPDATE ON delivery_attempts TO d0_api;
-- B1.1 생성 요청과 모델 호출
GRANT INSERT, UPDATE ON generations TO d0_api;
GRANT SELECT, INSERT, UPDATE ON llm_call_logs TO d0_api;
-- B1.2 초안 발행과 검토 편집기
GRANT INSERT ON reports TO d0_api;
-- A5.2 강의 배정과 학습 맥락
GRANT SELECT ON course_assignments TO d0_api;
GRANT SELECT, INSERT ON course_catalog, lessons, concepts, event_lessons, quiz_results,
 questions, enrollments TO d0_api;
-- B4.2 질문 분류
GRANT SELECT, INSERT, UPDATE ON question_analyses TO d0_api;
GRANT SELECT, INSERT ON question_labels TO d0_api;
COMMIT;
