#!/bin/sh
# Runs once, on an empty data directory, as the PostgreSQL superuser.
# Creates the two least-privilege roles the platform uses and keeps them
# apart: the migrator owns the schema, the runtime role can only read/write
# rows. Neither is a superuser; neither can create databases or roles.
set -eu

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  --set=migrator_password="$MIGRATOR_PASSWORD" \
  --set=app_password="$APP_PASSWORD" <<'SQL'
CREATE EXTENSION IF NOT EXISTS vector;

CREATE ROLE smart_market_migrator LOGIN PASSWORD :'migrator_password' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE smart_market_app LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEDB NOCREATEROLE;

-- The migrator owns the schema, so only migrations can change its shape.
ALTER SCHEMA public OWNER TO smart_market_migrator;

GRANT USAGE ON SCHEMA public TO smart_market_app;
GRANT CREATE, USAGE ON SCHEMA public TO smart_market_migrator;

-- Future tables and sequences created by the migrator are usable by the runtime role.
ALTER DEFAULT PRIVILEGES FOR ROLE smart_market_migrator IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO smart_market_app;
ALTER DEFAULT PRIVILEGES FOR ROLE smart_market_migrator IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO smart_market_app;

-- The runtime role must never be able to change the schema.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
SQL
