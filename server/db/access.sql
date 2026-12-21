BEGIN;
CREATE ROLE d0_api LOGIN PASSWORD 'local-api-only';
GRANT SELECT ON organizations, accounts, recipients, events, commands TO d0_api;
GRANT INSERT, DELETE ON commands TO d0_api;
COMMIT;
