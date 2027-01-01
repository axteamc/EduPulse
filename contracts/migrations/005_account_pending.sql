-- 가입 신청과 정지를 구분한다. 004 다음, 시드와 권한 앞에 적용한다. 담당: C.
-- 정지: active=false, pending=false. 가입 신청: active=false, pending=true.
-- 이미 꺼져 있던 계정은 정지로 둔다. 신청이었던 계정은 운영자가 확인해 직접 표시한다.
BEGIN;
DO $$ BEGIN
 IF to_regclass('course_assignments') IS NULL OR to_regclass('question_analyses') IS NULL
  OR NOT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid=to_regclass('recipients')
   AND attname='account_id' AND NOT attisdropped)
 THEN RAISE EXCEPTION '002, 003, 004를 먼저 적용한다'; END IF;
END $$;
ALTER TABLE accounts
 ADD COLUMN pending boolean NOT NULL DEFAULT false,
 ADD CONSTRAINT account_pending CHECK(NOT pending OR (NOT active AND role<>'ADMIN'));
COMMIT;
