-- EduPulse v1 / PostgreSQL 16 / empty schema
BEGIN;
CREATE TABLE organizations (
 id varchar(128) PRIMARY KEY, name text NOT NULL, active boolean NOT NULL DEFAULT true
);
CREATE TABLE accounts (
 id uuid PRIMARY KEY, org_id varchar(128) REFERENCES organizations, email text NOT NULL,
 password_hash text NOT NULL, role text NOT NULL CHECK(role IN ('REQUESTER','APPROVER','ADMIN')),
 active boolean NOT NULL DEFAULT true, UNIQUE(org_id,id),
 CHECK((role='ADMIN')=(org_id IS NULL))
);
CREATE UNIQUE INDEX account_login ON accounts(lower(email));
CREATE TABLE commands (
 actor_id uuid REFERENCES accounts, request_key uuid, operation text NOT NULL,
 input_hash char(64) NOT NULL, response_code smallint, response_body jsonb,
 expires_at timestamptz NOT NULL, PRIMARY KEY(actor_id,request_key)
);
CREATE TABLE batches (
 org_id varchar(128) REFERENCES organizations, id uuid, creator_id uuid NOT NULL,
 file_hash char(64) NOT NULL, date_from date NOT NULL, date_until date NOT NULL,
 unit text NOT NULL CHECK(unit IN ('PERCENT','FRACTION')), rule_version text NOT NULL,
 state text NOT NULL CHECK(state IN ('QUEUED','RUNNING','SUCCEEDED','FAILED')),
 source_ref text, error_code text, created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
 PRIMARY KEY(org_id,id), FOREIGN KEY(org_id,creator_id) REFERENCES accounts(org_id,id),
 CHECK(date_from<date_until)
);
CREATE UNIQUE INDEX batch_once ON batches(org_id,file_hash,date_from,date_until,unit,rule_version) WHERE state<>'FAILED';
CREATE TABLE import_rows (
 org_id varchar(128), batch_id uuid, row_no integer CHECK(row_no>0),
 disposition text NOT NULL CHECK(disposition IN ('ACCEPTED','DUPLICATE','QUARANTINED')),
 row_hash char(64) NOT NULL, PRIMARY KEY(org_id,batch_id,row_no),
 FOREIGN KEY(org_id,batch_id) REFERENCES batches
);
CREATE TABLE data_quality_logs (
 org_id varchar(128), batch_id uuid, row_no integer, code text, field_name text NOT NULL DEFAULT '*',
 evidence_rows integer[] NOT NULL DEFAULT '{}', PRIMARY KEY(org_id,batch_id,row_no,code,field_name),
 FOREIGN KEY(org_id,batch_id,row_no) REFERENCES import_rows
);
CREATE TABLE events (
 org_id varchar(128), batch_id uuid, event_id varchar(128), row_no integer NOT NULL,
 event_time timestamptz NOT NULL, event_name varchar(128) NOT NULL, user_id varchar(128) NOT NULL,
 course_id varchar(128), progress_rate numeric(5,2) CHECK(progress_rate BETWEEN 0 AND 100),
 session_id varchar(128), device_type varchar(128), eligible boolean NOT NULL,
 PRIMARY KEY(org_id,batch_id,event_id), UNIQUE(org_id,batch_id,row_no),
 FOREIGN KEY(org_id,batch_id,row_no) REFERENCES import_rows,
 CHECK(progress_rate IS NULL OR course_id IS NOT NULL)
);
CREATE INDEX activity ON events(org_id,batch_id,user_id,event_time DESC) WHERE eligible;
CREATE INDEX courses ON events(org_id,batch_id,course_id,event_time) WHERE eligible;
CREATE INDEX sessions ON events(org_id,batch_id,session_id,user_id,event_time);
CREATE TABLE recipients (
 org_id varchar(128) REFERENCES organizations, id uuid, user_id varchar(128),
 channel text NOT NULL CHECK(channel IN ('EMAIL','SLACK')), masked_label text NOT NULL,
 secret_ref text NOT NULL, version integer NOT NULL CHECK(version>0),
 active boolean NOT NULL, consent_at timestamptz, revoked_at timestamptz,
 PRIMARY KEY(org_id,id), CHECK(user_id IS NULL OR channel='EMAIL')
);
CREATE TABLE generations (
 org_id varchar(128), id uuid, batch_id uuid NOT NULL, creator_id uuid NOT NULL,
 week_start date NOT NULL CHECK(extract(isodow FROM week_start)=1), course_id varchar(128),
 recipient_id uuid NOT NULL, recipient_version integer NOT NULL, facts jsonb NOT NULL,
 metric_version text NOT NULL, state text NOT NULL CHECK(state IN ('QUEUED','RUNNING','SUCCEEDED','FAILED')),
 error_code text, created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
 PRIMARY KEY(org_id,id), FOREIGN KEY(org_id,batch_id) REFERENCES batches,
 FOREIGN KEY(org_id,recipient_id) REFERENCES recipients,
 FOREIGN KEY(org_id,creator_id) REFERENCES accounts(org_id,id),
 UNIQUE(org_id,id,creator_id,week_start,recipient_id,recipient_version)
);
CREATE TABLE llm_call_logs (
 org_id varchar(128), id uuid, generation_id uuid NOT NULL, request_id uuid NOT NULL,
 provider text NOT NULL, model text NOT NULL, template_version text NOT NULL,
 prompt_digest char(64) NOT NULL, response_digest char(64), safe_input text NOT NULL, safe_output text,
 tokens_in integer CHECK(tokens_in>=0), tokens_out integer CHECK(tokens_out>=0),
 price_in numeric(18,8) CHECK(price_in>=0), price_out numeric(18,8) CHECK(price_out>=0),
 cost_usd numeric(20,8) GENERATED ALWAYS AS ((tokens_in*price_in+tokens_out*price_out)/1000000) STORED,
 started_at timestamptz NOT NULL, latency_ms integer CHECK(latency_ms>=0),
 result text NOT NULL CHECK(result IN ('STARTED','OK','ERROR','TIMEOUT','INVALID')), error_code text,
 PRIMARY KEY(org_id,id), FOREIGN KEY(org_id,generation_id) REFERENCES generations
);
CREATE TABLE reports (
 org_id varchar(128), id uuid, generation_id uuid NOT NULL, parent_id uuid, author_id uuid NOT NULL,
 week_start date NOT NULL, course_id varchar(128), recipient_id uuid NOT NULL, recipient_version integer NOT NULL,
 status text NOT NULL CHECK(status IN ('DRAFT','PENDING','APPROVED','REJECTED','SENT')),
 version integer NOT NULL CHECK(version>0), body text NOT NULL CHECK(length(body) BETWEEN 1 AND 8000),
 approved_by uuid, approved_at timestamptz, approval_hash char(64), sent_at timestamptz, rejection_reason text,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(org_id,id), FOREIGN KEY(org_id,parent_id) REFERENCES reports,
 FOREIGN KEY(org_id,approved_by) REFERENCES accounts(org_id,id),
 FOREIGN KEY(org_id,generation_id,author_id,week_start,recipient_id,recipient_version)
 REFERENCES generations(org_id,id,creator_id,week_start,recipient_id,recipient_version),
 CHECK(approved_by IS NULL OR approved_by<>author_id),
 CHECK((status IN ('APPROVED','SENT'))=(approved_at IS NOT NULL)),
 CHECK((approved_at IS NULL)=(approved_by IS NULL) AND (approved_at IS NULL)=(approval_hash IS NULL)),
 CHECK((status='SENT')=(sent_at IS NOT NULL)), CHECK((status='REJECTED')=(rejection_reason IS NOT NULL))
);
CREATE UNIQUE INDEX report_slot ON reports(org_id,week_start,course_id,recipient_id) NULLS NOT DISTINCT WHERE status<>'REJECTED';
CREATE UNIQUE INDEX original_report ON reports(org_id,generation_id) WHERE parent_id IS NULL;
CREATE INDEX inbox ON reports(org_id,status,updated_at DESC,id);
CREATE TABLE deliveries (
 org_id varchar(128), id uuid, report_id uuid NOT NULL, requested_by uuid NOT NULL,
 approval_hash char(64) NOT NULL, state text NOT NULL CHECK(state IN ('QUEUED','SENDING','ACCEPTED','FAILED','UNKNOWN')),
 created_at timestamptz NOT NULL DEFAULT now(), lease_until timestamptz, accepted_at timestamptz,
 provider_ref text, error_code text, PRIMARY KEY(org_id,id), UNIQUE(org_id,report_id),
 FOREIGN KEY(org_id,report_id) REFERENCES reports, FOREIGN KEY(org_id,requested_by) REFERENCES accounts(org_id,id),
 CHECK((state='ACCEPTED')=(accepted_at IS NOT NULL)), CHECK(state<>'ACCEPTED' OR provider_ref IS NOT NULL)
);
CREATE INDEX work_queue ON deliveries(created_at,id) WHERE state='QUEUED';
CREATE TABLE delivery_attempts (
 org_id varchar(128), delivery_id uuid, attempt_no integer CHECK(attempt_no>0),
 started_at timestamptz NOT NULL, ended_at timestamptz, outcome text NOT NULL
 CHECK(outcome IN ('SENDING','ACCEPTED','FAILED','UNKNOWN')), error_code text, provider_ref text,
 PRIMARY KEY(org_id,delivery_id,attempt_no), FOREIGN KEY(org_id,delivery_id) REFERENCES deliveries
);
CREATE TABLE report_audit_logs (
 org_id varchar(128), report_id uuid, version integer CHECK(version>0),
 actor_id uuid REFERENCES accounts, action text NOT NULL, before_status text, after_status text NOT NULL,
 reason text, request_id uuid NOT NULL, body_hash char(64) NOT NULL, recorded_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(org_id,report_id,version), FOREIGN KEY(org_id,report_id) REFERENCES reports
);
CREATE INDEX history ON report_audit_logs(org_id,recorded_at DESC,report_id,version);
CREATE INDEX usage_time ON llm_call_logs(org_id,started_at DESC,id);
COMMIT;
