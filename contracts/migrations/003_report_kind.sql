-- 질문 분류와 리포트 종류. 예정(B4.2): 아직 어떤 환경에도 연결하지 않았다. 담당: B.
BEGIN;

-- 차시별 질문 묶음 한 번의 분류. 실패하면 기존 question_labels를 그대로 둔다.
CREATE TABLE question_analyses (
 org_id varchar(128), id uuid, batch_id uuid NOT NULL, lesson_id varchar(128) NOT NULL,
 input_hash char(64) NOT NULL,
 state text NOT NULL CHECK(state IN ('QUEUED','RUNNING','SUCCEEDED','FAILED')),
 error_code text, created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
 PRIMARY KEY(org_id,id), FOREIGN KEY(org_id,batch_id,lesson_id) REFERENCES lessons
);
CREATE UNIQUE INDEX analysis_once
 ON question_analyses(org_id,batch_id,lesson_id,input_hash) WHERE state<>'FAILED';
-- analysis_id는 처음 분류한 묶음이다. 같은 질문을 이어받으면 이전 배치의 묶음을 가리킨다.
CREATE TABLE question_labels (
 org_id varchar(128), batch_id uuid, question_id varchar(128), lesson_id varchar(128) NOT NULL,
 analysis_id uuid NOT NULL, label text NOT NULL CHECK(label IN ('CONCEPT','OTHER','UNCLEAR')),
 concept_id varchar(128),
 PRIMARY KEY(org_id,batch_id,question_id),
 FOREIGN KEY(org_id,batch_id,lesson_id,question_id) REFERENCES questions(org_id,batch_id,lesson_id,question_id),
 FOREIGN KEY(org_id,batch_id,lesson_id,concept_id) REFERENCES concepts(org_id,batch_id,lesson_id,concept_id),
 FOREIGN KEY(org_id,analysis_id) REFERENCES question_analyses,
 CHECK((label='CONCEPT')=(concept_id IS NOT NULL))
);

-- 호출 기록은 생성과 질문 분류 중 하나에만 속한다. 분류 전문은 30일 뒤 비운다.
ALTER TABLE llm_call_logs
 ALTER COLUMN generation_id DROP NOT NULL,
 ALTER COLUMN safe_input DROP NOT NULL,
 ADD COLUMN analysis_id uuid,
 ADD COLUMN purged_at timestamptz,
 ADD FOREIGN KEY(org_id,analysis_id) REFERENCES question_analyses,
 ADD CONSTRAINT call_target CHECK(num_nonnulls(generation_id,analysis_id)=1),
 ADD CONSTRAINT call_purge CHECK(
  (purged_at IS NULL)=(safe_input IS NOT NULL)
  AND (purged_at IS NULL OR (safe_output IS NULL AND analysis_id IS NOT NULL)));

-- 리포트 종류. 기존 행은 수신처에 학습자가 있으면 안내문, 없으면 기관 보고서다.
ALTER TABLE generations ADD COLUMN kind text
 CHECK(kind IN ('ORG_SUMMARY','PERSONAL_COACHING','COURSE_IMPROVEMENT'));
ALTER TABLE reports ADD COLUMN kind text
 CHECK(kind IN ('ORG_SUMMARY','PERSONAL_COACHING','COURSE_IMPROVEMENT'));
UPDATE generations g
 SET kind=CASE WHEN r.user_id IS NULL THEN 'ORG_SUMMARY' ELSE 'PERSONAL_COACHING' END
 FROM recipients r WHERE r.org_id=g.org_id AND r.id=g.recipient_id;
UPDATE reports p SET kind=g.kind
 FROM generations g WHERE g.org_id=p.org_id AND g.id=p.generation_id;
ALTER TABLE reports
 DROP CONSTRAINT reports_org_id_generation_id_author_id_week_start_recipien_fkey;
ALTER TABLE generations
 DROP CONSTRAINT generations_org_id_id_creator_id_week_start_recipient_id_re_key,
 ALTER COLUMN kind SET NOT NULL,
 ADD CONSTRAINT generation_course CHECK(kind<>'COURSE_IMPROVEMENT' OR course_id IS NOT NULL),
 ADD CONSTRAINT generation_source
  UNIQUE(org_id,id,creator_id,week_start,recipient_id,recipient_version,kind);
ALTER TABLE reports
 ALTER COLUMN kind SET NOT NULL,
 ADD CONSTRAINT report_course CHECK(kind<>'COURSE_IMPROVEMENT' OR course_id IS NOT NULL),
 ADD CONSTRAINT report_source
  FOREIGN KEY(org_id,generation_id,author_id,week_start,recipient_id,recipient_version,kind)
  REFERENCES generations(org_id,id,creator_id,week_start,recipient_id,recipient_version,kind);
DROP INDEX report_slot;
CREATE UNIQUE INDEX report_slot ON reports(org_id,week_start,course_id,recipient_id,kind)
 NULLS NOT DISTINCT WHERE status<>'REJECTED';
COMMIT;
