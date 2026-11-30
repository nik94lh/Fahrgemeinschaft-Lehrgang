-- Run as the PostgreSQL bootstrap administrator in the dedicated BMS database.
-- Set the two login passwords separately using psql's \password command.
BEGIN;

DO $provision$
DECLARE
    role_name name;
    relation record;
BEGIN
    IF current_database() IN ('postgres', 'template0', 'template1') OR NOT EXISTS (
        SELECT FROM pg_database JOIN pg_roles ON pg_database.datdba = pg_roles.oid
        WHERE datname = current_database() AND rolname = current_user AND rolsuper
    ) THEN
        RAISE EXCEPTION 'Run as the bootstrap administrator in a dedicated BMS database';
    END IF;

    IF to_regclass('public.bookings_participant') IS NULL AND EXISTS (
        SELECT FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r', 'p', 'S', 'v', 'm', 'f')
    ) THEN
        RAISE EXCEPTION 'The public schema must be empty or contain an existing BMS installation';
    END IF;

    FOREACH role_name IN ARRAY ARRAY['bms_migrator'::name, 'bms_runtime'::name] LOOP
        IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = role_name) THEN
            EXECUTE format(
                'CREATE ROLE %I LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS',
                role_name
            );
        ELSIF EXISTS (
            SELECT FROM pg_roles
            WHERE rolname = role_name AND (
                NOT rolcanlogin OR rolinherit OR rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls
                OR EXISTS (SELECT FROM pg_auth_members WHERE member = pg_roles.oid)
            )
        ) THEN
            RAISE EXCEPTION 'Existing role % has unexpected attributes or memberships', role_name;
        END IF;
    END LOOP;

    -- PostgreSQL transfers the indexes and owned sequences along with each table.
    FOR relation IN
        SELECT relname FROM pg_class
        WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r', 'p') AND relowner <> 'bms_migrator'::regrole
    LOOP
        EXECUTE format('ALTER TABLE public.%I OWNER TO bms_migrator', relation.relname);
    END LOOP;

    FOR relation IN
        SELECT relname FROM pg_class
        WHERE relnamespace = 'public'::regnamespace AND relkind = 'S' AND relowner <> 'bms_migrator'::regrole
    LOOP
        EXECUTE format('ALTER SEQUENCE public.%I OWNER TO bms_migrator', relation.relname);
    END LOOP;

    EXECUTE format('REVOKE ALL ON DATABASE %I FROM PUBLIC, bms_migrator, bms_runtime', current_database());
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO bms_migrator, bms_runtime', current_database());
END
$provision$;

REVOKE ALL ON SCHEMA public FROM PUBLIC, bms_migrator, bms_runtime;
GRANT USAGE, CREATE ON SCHEMA public TO bms_migrator;
GRANT USAGE ON SCHEMA public TO bms_runtime;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, bms_runtime;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC, bms_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO bms_runtime;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO bms_runtime;

ALTER DEFAULT PRIVILEGES FOR ROLE bms_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO bms_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE bms_migrator IN SCHEMA public
    GRANT USAGE ON SEQUENCES TO bms_runtime;

COMMIT;
