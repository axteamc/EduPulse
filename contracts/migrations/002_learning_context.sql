-- 강의 맥락과 강의 배정. 예정(A5.2): 아직 어떤 환경에도 연결하지 않았다.
-- 담당: 맥락 표는 A, course_assignments는 D.
-- 적용 순서: schema.sql, 002, 003, 004, 시드, 권한.
BEGIN;

-- 배치 출처. 기존 행은 출처를 기록하지 않았으므로 null로 둔다.
ALTER TABLE batches
 ADD COLUMN source text CHECK(source IN ('PROVIDED','SIMULATED')),
 ADD COLUMN context_hash char(64),
 ADD COLUMN names_checked boolean;
DROP INDEX batch_once;
CREATE UNIQUE INDEX batch_once
 ON batches(org_id,file_hash,date_from,date_until,unit,rule_version,context_hash)
 NULLS NOT DISTINCT WHERE state<>'FAILED';

-- 배치와 무관한 현재 권한. course_id가 null이면 기관 전체(보고 담당). end_on 당일부터 무효.
CREATE TABLE course_assignments (
 org_id varchar(128), id uuid, account_id uuid NOT NULL, course_id varchar(128),
 start_on date NOT NULL, end_on date,
 PRIMARY KEY(org_id,id), FOREIGN KEY(org_id,account_id) REFERENCES accounts(org_id,id),
 CHECK(end_on IS NULL OR end_on>=start_on)
);
CREATE UNIQUE INDEX assignment_once
 ON course_assignments(org_id,account_id,course_id,start_on) NULLS NOT DISTINCT;

CREATE TABLE course_catalog (
 org_id varchar(128), batch_id uuid, course_id varchar(128),
 version text NOT NULL, title text NOT NULL,
 PRIMARY KEY(org_id,batch_id,course_id), FOREIGN KEY(org_id,batch_id) REFERENCES batches
);
CREATE TABLE lessons (
 org_id varchar(128), batch_id uuid, lesson_id varchar(128), course_id varchar(128) NOT NULL,
 position integer NOT NULL CHECK(position>0), title text NOT NULL,
 type text NOT NULL CHECK(type IN ('THEORY','PRACTICE','ASSESSMENT')), objective text NOT NULL,
 PRIMARY KEY(org_id,batch_id,lesson_id), UNIQUE(org_id,batch_id,course_id,lesson_id),
 UNIQUE(org_id,batch_id,course_id,position),
 FOREIGN KEY(org_id,batch_id,course_id) REFERENCES course_catalog
);
CREATE TABLE concepts (
 org_id varchar(128), batch_id uuid, concept_id varchar(128), lesson_id varchar(128) NOT NULL,
 name text NOT NULL,
 PRIMARY KEY(org_id,batch_id,concept_id), UNIQUE(org_id,batch_id,lesson_id,concept_id),
 FOREIGN KEY(org_id,batch_id,lesson_id) REFERENCES lessons
);

-- 이벤트의 강좌와 차시의 강좌가 같은지는 적재기가 검사한다(A5.2).
CREATE TABLE event_lessons (
 org_id varchar(128), batch_id uuid, event_id varchar(128), lesson_id varchar(128) NOT NULL,
 PRIMARY KEY(org_id,batch_id,event_id), UNIQUE(org_id,batch_id,event_id,lesson_id),
 FOREIGN KEY(org_id,batch_id,event_id) REFERENCES events,
 FOREIGN KEY(org_id,batch_id,lesson_id) REFERENCES lessons
);
-- lesson_id를 함께 두어 다른 차시의 개념이 연결되지 않게 한다.
CREATE TABLE quiz_results (
 org_id varchar(128), batch_id uuid, event_id varchar(128), item_id varchar(128),
 lesson_id varchar(128) NOT NULL, concept_id varchar(128) NOT NULL, correct boolean NOT NULL,
 PRIMARY KEY(org_id,batch_id,event_id,item_id),
 FOREIGN KEY(org_id,batch_id,event_id,lesson_id) REFERENCES event_lessons(org_id,batch_id,event_id,lesson_id),
 FOREIGN KEY(org_id,batch_id,lesson_id,concept_id) REFERENCES concepts(org_id,batch_id,lesson_id,concept_id)
);
-- safe_text에는 이름과 연락처를 가린 뒤의 글만 넣는다. 원문은 저장하지 않는다.
CREATE TABLE questions (
 org_id varchar(128), batch_id uuid, question_id varchar(128), user_id varchar(128) NOT NULL,
 course_id varchar(128) NOT NULL, lesson_id varchar(128) NOT NULL, asked_at timestamptz NOT NULL,
 safe_text text NOT NULL CHECK(length(safe_text) BETWEEN 1 AND 500),
 PRIMARY KEY(org_id,batch_id,question_id), UNIQUE(org_id,batch_id,lesson_id,question_id),
 FOREIGN KEY(org_id,batch_id,course_id,lesson_id) REFERENCES lessons(org_id,batch_id,course_id,lesson_id)
);
CREATE INDEX question_time ON questions(org_id,batch_id,course_id,lesson_id,asked_at DESC);
CREATE TABLE enrollments (
 org_id varchar(128), batch_id uuid, user_id varchar(128), course_id varchar(128),
 enrolled_on date NOT NULL, ended_on date,
 status text NOT NULL CHECK(status IN ('ACTIVE','PAUSED','ENDED')),
 PRIMARY KEY(org_id,batch_id,user_id,course_id),
 FOREIGN KEY(org_id,batch_id,course_id) REFERENCES course_catalog,
 CHECK((status='ACTIVE')=(ended_on IS NULL)), CHECK(ended_on>=enrolled_on)
);
COMMIT;
