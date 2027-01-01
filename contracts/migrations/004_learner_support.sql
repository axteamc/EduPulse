-- 안내 대상과 내부 수신처. 예정(B5.2): 아직 어떤 환경에도 연결하지 않았다. 담당: C.
BEGIN;

-- 내부 수신처에 연결한 계정. null이면 공용 수신처라 승인자 본인인지 알 수 없다.
ALTER TABLE recipients
 ADD COLUMN account_id uuid,
 ADD FOREIGN KEY(org_id,account_id) REFERENCES accounts(org_id,id),
 ADD CONSTRAINT recipient_owner CHECK(account_id IS NULL OR user_id IS NULL);

-- 안내 대상 학습자. 기존 안내문은 같은 주에 여러 건일 수 있어 null로 둔다.
-- 새 안내문에 값이 있는지는 생성 요청에서 검사한다(B5.2).
ALTER TABLE generations
 ADD COLUMN subject_user_id varchar(128),
 ADD CONSTRAINT generation_subject CHECK(subject_user_id IS NULL OR kind='PERSONAL_COACHING'),
 ADD CONSTRAINT generation_learner UNIQUE(org_id,id,subject_user_id);
ALTER TABLE reports
 ADD COLUMN subject_user_id varchar(128),
 ADD CONSTRAINT report_subject CHECK(subject_user_id IS NULL OR kind='PERSONAL_COACHING'),
 ADD CONSTRAINT report_learner FOREIGN KEY(org_id,generation_id,subject_user_id)
  REFERENCES generations(org_id,id,subject_user_id);

-- 한 사람에게 한 주에 안내 한 건. 강좌와 작성자를 넣지 않아 동시 요청도 하나만 남는다.
CREATE UNIQUE INDEX coaching_once ON generations(org_id,week_start,subject_user_id)
 WHERE subject_user_id IS NOT NULL AND state<>'FAILED';
CREATE UNIQUE INDEX coaching_report_once ON reports(org_id,week_start,subject_user_id)
 WHERE subject_user_id IS NOT NULL AND status<>'REJECTED';
COMMIT;
