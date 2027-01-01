-- d0_api 생성 뒤 events 소유자로 실행한다. 외부 API에 노출되는 public에 두지 않는다.
BEGIN;
CREATE SCHEMA ingest_private;
REVOKE ALL ON SCHEMA ingest_private FROM PUBLIC;
CREATE FUNCTION ingest_private.analyze_events() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $stats$
BEGIN
    ANALYZE public.events (org_id, batch_id, event_id);
END;
$stats$;
REVOKE ALL ON FUNCTION ingest_private.analyze_events() FROM PUBLIC;
GRANT USAGE ON SCHEMA ingest_private TO d0_api;
GRANT EXECUTE ON FUNCTION ingest_private.analyze_events() TO d0_api;
COMMIT;
