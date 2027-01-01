-- Synthetic local fixtures. Re-running preserves existing records.
BEGIN;
INSERT INTO organizations VALUES ('O1','One'), ('O2','Two') ON CONFLICT DO NOTHING;

INSERT INTO accounts (id, org_id, email, password_hash, role, active)
SELECT md5(login)::uuid, org, login || '@example.test',
       '$argon2id$v=19$m=65536,t=3,p=4$zMh29YMwHyqGLz/mZDQyJA$3FkqJvRmQB6N0gs9X54cddovsZDd4ILVNZYPxLBDbd0',
       kind, login <> 'inactive'
FROM (VALUES ('r1','O1','REQUESTER'), ('p1','O1','APPROVER'),
             ('r2','O2','REQUESTER'), ('p2','O2','APPROVER'),
             ('admin',NULL,'ADMIN'), ('inactive','O1','REQUESTER')) a(login,org,kind)
ON CONFLICT DO NOTHING;

-- r1·r2는 보고 담당(기관 전체)이다.
INSERT INTO course_assignments (org_id, id, account_id, start_on)
SELECT org_id, md5('assignment-' || email)::uuid, id, '2020-01-01'
FROM accounts WHERE email IN ('r1@example.test','r2@example.test') ON CONFLICT DO NOTHING;

INSERT INTO recipients
SELECT id, md5(id || label)::uuid, learner, channel, label, 'mock/' || id || '/' || label,
       1, true, '2025-03-02T15:00Z', NULL
FROM organizations CROSS JOIN (VALUES ('personal','U1','EMAIL'), ('group',NULL,'EMAIL'),
                                     ('slack',NULL,'SLACK')) r(label,learner,channel)
WHERE id IN ('O1','O2') ON CONFLICT DO NOTHING;

INSERT INTO batches (org_id,id,creator_id,file_hash,date_from,date_until,unit,rule_version,state,created_at,finished_at)
SELECT org_id, md5(org_id)::uuid, id, repeat('a',64), '2025-02-24', '2025-03-03',
       'PERCENT','d0','SUCCEEDED','2025-03-02T15:00Z','2025-03-02T15:00Z'
FROM accounts WHERE email IN ('r1@example.test','r2@example.test') ON CONFLICT DO NOTHING;

INSERT INTO import_rows
SELECT id, md5(id)::uuid, n, 'ACCEPTED', repeat(n::text,64)
FROM organizations CROSS JOIN generate_series(1,2) n
WHERE id IN ('O1','O2') ON CONFLICT DO NOTHING;

INSERT INTO events (org_id,batch_id,event_id,row_no,event_time,event_name,user_id,course_id,eligible)
SELECT org_id, batch_id, 'E' || row_no, row_no, '2025-02-28T01:00Z','view','U1','K' || row_no,true
FROM import_rows WHERE batch_id=md5(org_id)::uuid AND row_no IN (1,2)
ON CONFLICT DO NOTHING;
COMMIT;
