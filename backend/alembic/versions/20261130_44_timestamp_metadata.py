"""Track standardized timestamps without rewriting historical records."""

from alembic import op


revision = "20261130_44"
down_revision = "20261128_43"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE public.crm_timestamp_metadata (
            entity_name TEXT NOT NULL,
            record_id TEXT NOT NULL,
            field_name TEXT NOT NULL,
            convention TEXT NOT NULL CHECK (convention = 'utc-v1'),
            recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            PRIMARY KEY (entity_name, record_id, field_name)
        )
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.crm_mark_timestamp_metadata()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $function$
        DECLARE
            new_row JSONB;
            old_row JSONB;
            key_columns TEXT[];
            timestamp_columns TEXT[];
            key_column TEXT;
            timestamp_column TEXT;
            key_object JSONB := '{}'::JSONB;
            v_record_id TEXT;
            v_timestamp_convention TEXT;
            v_timestamp_transaction_id TEXT;
        BEGIN
            v_timestamp_convention :=
                current_setting('crm.timestamp_convention', TRUE);
            v_timestamp_transaction_id :=
                current_setting('crm.timestamp_transaction_id', TRUE);

            IF TG_OP = 'DELETE' THEN
                new_row := to_jsonb(OLD);
            ELSE
                new_row := to_jsonb(NEW);
            END IF;
            IF TG_OP = 'UPDATE' THEN
                old_row := to_jsonb(OLD);
            END IF;

            key_columns := string_to_array(TG_ARGV[0], ',');
            IF cardinality(key_columns) = 1 THEN
                v_record_id := new_row ->> key_columns[1];
            ELSE
                FOREACH key_column IN ARRAY key_columns LOOP
                    key_object := key_object || jsonb_build_object(
                        key_column, new_row -> key_column
                    );
                END LOOP;
                v_record_id := key_object::TEXT;
            END IF;

            IF TG_OP = 'DELETE' THEN
                DELETE FROM public.crm_timestamp_metadata
                WHERE entity_name = TG_TABLE_SCHEMA || '.' || TG_TABLE_NAME
                  AND record_id = v_record_id;
                RETURN OLD;
            END IF;

            timestamp_columns := string_to_array(TG_ARGV[1], ',');
            FOREACH timestamp_column IN ARRAY timestamp_columns LOOP
                IF TG_OP = 'INSERT'
                   OR (new_row -> timestamp_column)
                      IS DISTINCT FROM (old_row -> timestamp_column) THEN
                    IF new_row -> timestamp_column IS NULL
                       OR new_row -> timestamp_column = 'null'::JSONB THEN
                        DELETE FROM public.crm_timestamp_metadata
                        WHERE entity_name =
                              TG_TABLE_SCHEMA || '.' || TG_TABLE_NAME
                          AND record_id = v_record_id
                          AND field_name = timestamp_column;
                    ELSIF v_timestamp_convention = 'utc-v1'
                       AND v_timestamp_transaction_id =
                           txid_current()::TEXT THEN
                        INSERT INTO public.crm_timestamp_metadata (
                            entity_name, record_id, field_name, convention
                        )
                        VALUES (
                            TG_TABLE_SCHEMA || '.' || TG_TABLE_NAME,
                            v_record_id,
                            timestamp_column,
                            'utc-v1'
                        )
                        ON CONFLICT (entity_name, record_id, field_name)
                        DO UPDATE SET
                            convention = EXCLUDED.convention,
                            recorded_at = clock_timestamp();
                    ELSE
                        DELETE FROM public.crm_timestamp_metadata
                        WHERE entity_name =
                              TG_TABLE_SCHEMA || '.' || TG_TABLE_NAME
                          AND record_id = v_record_id
                          AND field_name = timestamp_column;
                    END IF;
                END IF;
            END LOOP;
            RETURN NEW;
        END;
        $function$
        """
    )
    op.execute(
        """
        DO $migration$
        DECLARE
            table_row RECORD;
            key_columns TEXT;
            timestamp_columns TEXT;
        BEGIN
            FOR table_row IN
                SELECT c.oid, n.nspname AS table_schema, c.relname AS table_name
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public'
                  AND c.relkind IN ('r', 'p')
                  AND c.relname <> 'crm_timestamp_metadata'
                  AND EXISTS (
                      SELECT 1
                      FROM pg_attribute a
                      WHERE a.attrelid = c.oid
                        AND a.attnum > 0
                        AND NOT a.attisdropped
                        AND a.atttypid IN (
                            'timestamp'::regtype,
                            'timestamptz'::regtype
                        )
                  )
            LOOP
                SELECT string_agg(a.attname, ',' ORDER BY key_column.ordinality)
                INTO key_columns
                FROM pg_index i
                CROSS JOIN LATERAL unnest(i.indkey)
                    WITH ORDINALITY AS key_column(attnum, ordinality)
                JOIN pg_attribute a
                  ON a.attrelid = i.indrelid
                 AND a.attnum = key_column.attnum
                WHERE i.indrelid = table_row.oid
                  AND i.indisprimary;

                IF key_columns IS NULL THEN
                    RAISE EXCEPTION
                        'Timestamp table %.% has no primary key',
                        table_row.table_schema,
                        table_row.table_name;
                END IF;

                SELECT string_agg(a.attname, ',' ORDER BY a.attnum)
                INTO timestamp_columns
                FROM pg_attribute a
                WHERE a.attrelid = table_row.oid
                  AND a.attnum > 0
                  AND NOT a.attisdropped
                  AND a.atttypid IN (
                      'timestamp'::regtype,
                      'timestamptz'::regtype
                  );

                EXECUTE format(
                    'CREATE TRIGGER crm_mark_timestamp_metadata '
                    'AFTER INSERT OR UPDATE OR DELETE ON %I.%I '
                    'FOR EACH ROW EXECUTE FUNCTION '
                    'public.crm_mark_timestamp_metadata(%L, %L)',
                    table_row.table_schema,
                    table_row.table_name,
                    key_columns,
                    timestamp_columns
                );
            END LOOP;
        END;
        $migration$;
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "Revision 20261130_44 is forward-only because downgrading would "
        "discard timestamp metadata."
    )
