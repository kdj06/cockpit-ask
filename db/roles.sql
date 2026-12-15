-- Read-only role for the query API. Run after schema.sql and the data load, as a superuser:
--   psql -v reader_password="$COCKPIT_READER_PASSWORD" -f roles.sql
-- The password comes from the environment; it is never stored in this repository.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'cockpit_reader') THEN
        CREATE ROLE cockpit_reader LOGIN;
    END IF;
END $$;

ALTER ROLE cockpit_reader PASSWORD :'reader_password';
ALTER ROLE cockpit_reader NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
ALTER ROLE cockpit_reader CONNECTION LIMIT 10;

-- Every session of this role is read-only and short-lived.
ALTER ROLE cockpit_reader SET default_transaction_read_only = on;
ALTER ROLE cockpit_reader SET statement_timeout = '10s';
ALTER ROLE cockpit_reader SET idle_in_transaction_session_timeout = '30s';
ALTER ROLE cockpit_reader SET search_path = motor;

-- No temporary tables either (a session could otherwise switch off read-only and create one).
DO $$
BEGIN
    EXECUTE format('REVOKE TEMPORARY ON DATABASE %I FROM PUBLIC', current_database());
    EXECUTE format('REVOKE ALL ON DATABASE %I FROM cockpit_reader', current_database());
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO cockpit_reader', current_database());
END $$;

-- Only SELECT on the motor schema; nothing anywhere else.
REVOKE ALL ON SCHEMA public FROM cockpit_reader;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA motor TO cockpit_reader;
REVOKE ALL ON ALL TABLES IN SCHEMA motor FROM cockpit_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA motor TO cockpit_reader;
