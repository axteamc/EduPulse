-- Run after schema.sql on a disposable empty database only.
BEGIN;
DO $test$
DECLARE
 a uuid := gen_random_uuid();
 p uuid := gen_random_uuid();
 b uuid := gen_random_uuid();
 g uuid := gen_random_uuid();
 r uuid := gen_random_uuid();
 t uuid := gen_random_uuid();
 o text;
BEGIN
 INSERT INTO organizations VALUES ('O1','One'),('O2','Two');
 INSERT INTO accounts VALUES (a,'O1','r@example.test','test','REQUESTER'),(p,'O1','p@example.test','test','APPROVER');
 BEGIN
  INSERT INTO batches(org_id,id,creator_id,file_hash,date_from,date_until,unit,rule_version,state)
  VALUES ('O2',b,a,repeat('0',64),'2025-01-01','2025-03-01','PERCENT','v1','SUCCEEDED');
  RAISE EXCEPTION 'cross-tenant creator accepted';
 EXCEPTION WHEN foreign_key_violation THEN NULL;
 END;
 FOREACH o IN ARRAY ARRAY['O1','O2'] LOOP
  IF o='O2' THEN
   a:=gen_random_uuid();
   INSERT INTO accounts VALUES (a,o,'r2@example.test','test','REQUESTER');
  END IF;
  INSERT INTO batches(org_id,id,creator_id,file_hash,date_from,date_until,unit,rule_version,state)
  VALUES (o,b,a,repeat('0',64),'2025-01-01','2025-03-01','PERCENT','v1','SUCCEEDED');
  INSERT INTO import_rows VALUES(o,b,1,'ACCEPTED',repeat('1',64));
  INSERT INTO events(org_id,batch_id,event_id,row_no,event_time,event_name,user_id,eligible)
  VALUES(o,b,'E1',1,'2025-02-17','login','U1',true);
 END LOOP;
 SELECT id INTO STRICT a FROM accounts WHERE email='r@example.test';
 INSERT INTO import_rows VALUES('O1',b,2,'ACCEPTED',repeat('2',64));
 BEGIN
  INSERT INTO events(org_id,batch_id,event_id,row_no,event_time,event_name,user_id,eligible)
  VALUES('O1',b,'E1',2,'2025-02-17','login','U1',true);
  RAISE EXCEPTION 'duplicate event accepted';
 EXCEPTION WHEN unique_violation THEN NULL;
 END;
 INSERT INTO recipients VALUES('O1',t,NULL,'EMAIL','demo','mock',1,true,now(),NULL);
 INSERT INTO generations(org_id,id,batch_id,creator_id,week_start,recipient_id,recipient_version,facts,metric_version,state)
 VALUES('O1',g,b,a,'2025-02-17',t,1,'{}','v1','SUCCEEDED');
 INSERT INTO reports(org_id,id,generation_id,author_id,week_start,recipient_id,recipient_version,status,version,body,approved_by,approved_at,approval_hash)
 VALUES('O1',r,g,a,'2025-02-17',t,1,'APPROVED',3,'demo',p,now(),repeat('a',64));
 BEGIN
  INSERT INTO reports(org_id,id,generation_id,parent_id,author_id,week_start,recipient_id,recipient_version,status,version,body)
  VALUES('O1',gen_random_uuid(),g,r,a,'2025-02-17',t,1,'DRAFT',1,'demo');
  RAISE EXCEPTION 'duplicate active slot accepted';
 EXCEPTION WHEN unique_violation THEN NULL;
 END;
 INSERT INTO deliveries VALUES('O1',gen_random_uuid(),r,p,repeat('a',64),'QUEUED');
 BEGIN
  INSERT INTO deliveries VALUES('O1',gen_random_uuid(),r,p,repeat('a',64),'QUEUED');
  RAISE EXCEPTION 'second delivery accepted';
 EXCEPTION WHEN unique_violation THEN NULL;
 END;
 RAISE NOTICE 'EduPulse constraints passed';
END
$test$;
ROLLBACK;
