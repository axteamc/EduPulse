"""시연판 회원가입에 필요한 DB 권한. 소유자 접속으로 실행하고, 되풀이해도 결과가 같다.

앱 역할은 가입 신청만 만들고, 승인하고, 지울 수 있다. 정지한 계정과 관리자는 바꾸지 못한다.
강의 배정은 승인을 기다리는 교육자의 기관 전체 배정만 넣을 수 있다. 그래서 배정을 먼저 넣고
계정을 켠다. 표에 열려 있던 옛 정책은 걷어 낸다.
"""

GRANT = """
ALTER TABLE accounts ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS app_all ON accounts;
DROP POLICY IF EXISTS signup_read ON accounts;
DROP POLICY IF EXISTS signup_request ON accounts;
DROP POLICY IF EXISTS signup_approve ON accounts;
DROP POLICY IF EXISTS signup_reject ON accounts;
CREATE POLICY signup_read ON accounts FOR SELECT TO d0_api USING (true);
CREATE POLICY signup_request ON accounts FOR INSERT TO d0_api
 WITH CHECK (pending AND NOT active AND role IN ('REQUESTER','APPROVER'));
CREATE POLICY signup_approve ON accounts FOR UPDATE TO d0_api
 USING (pending) WITH CHECK (active AND NOT pending AND role IN ('REQUESTER','APPROVER'));
CREATE POLICY signup_reject ON accounts FOR DELETE TO d0_api USING (pending);
GRANT INSERT, DELETE, UPDATE (active, pending) ON accounts TO d0_api;
ALTER TABLE course_assignments ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS app_all ON course_assignments;
DROP POLICY IF EXISTS assignment_read ON course_assignments;
DROP POLICY IF EXISTS assignment_signup ON course_assignments;
CREATE POLICY assignment_read ON course_assignments FOR SELECT TO d0_api USING (true);
CREATE POLICY assignment_signup ON course_assignments FOR INSERT TO d0_api
 WITH CHECK (course_id IS NULL AND end_on IS NULL AND EXISTS (SELECT 1 FROM accounts a
  WHERE a.org_id=course_assignments.org_id AND a.id=course_assignments.account_id
  AND a.pending AND a.role='REQUESTER'));
GRANT INSERT ON course_assignments TO d0_api;
"""

REVOKE = """
REVOKE INSERT ON course_assignments FROM d0_api;
DROP POLICY assignment_read ON course_assignments;
DROP POLICY assignment_signup ON course_assignments;
ALTER TABLE course_assignments DISABLE ROW LEVEL SECURITY;
REVOKE INSERT, DELETE, UPDATE (active, pending) ON accounts FROM d0_api;
DROP POLICY signup_read ON accounts;
DROP POLICY signup_request ON accounts;
DROP POLICY signup_approve ON accounts;
DROP POLICY signup_reject ON accounts;
ALTER TABLE accounts DISABLE ROW LEVEL SECURITY;
"""
