"""Shared CRM timestamp normalization and legacy metadata helpers."""

import json
from datetime import datetime, timezone
from typing import Any, Iterable, Literal, Mapping
from zoneinfo import ZoneInfo

from sqlalchemy import String, cast, exists, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.sql.elements import ColumnElement

from backend.database import crm_timestamp_metadata_table


IST = ZoneInfo("Asia/Kolkata")
STANDARDIZED_TIMESTAMP_CONVENTION = "utc-v1"


def normalize_datetime_input(value: datetime) -> datetime:
    """Interpret naive user input as IST and return an aware UTC datetime."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=IST)
    return value.astimezone(timezone.utc)


def utc_naive(value: datetime) -> datetime:
    """Return a UTC wall-clock value for legacy timezone-less columns."""
    return normalize_datetime_input(value).replace(tzinfo=None)


def utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def opt_in_utc_timestamp_metadata(connection: Connection) -> None:
    """Mark this transaction's PostgreSQL writes as normalized UTC values."""
    if getattr(getattr(connection, "dialect", None), "name", None) != "postgresql":
        return
    connection.execute(
        text("SET LOCAL crm.timestamp_convention = 'utc-v1'")
    )
    connection.execute(
        text(
            "SELECT set_config("
            "'crm.timestamp_transaction_id', txid_current()::text, TRUE)"
        )
    )


def opt_in_utc_timestamp_metadata_cursor(cursor: Any) -> None:
    """Set the same transaction-local opt-in through a DB-API cursor."""
    cursor.execute("SET LOCAL crm.timestamp_convention = 'utc-v1'")
    cursor.execute(
        "SELECT set_config("
        "'crm.timestamp_transaction_id', txid_current()::text, TRUE)"
    )


def timestamp_is_standardized(
    entity_name: str,
    record_id_column: ColumnElement[Any],
    field_name: str,
) -> ColumnElement[bool]:
    return exists(
        select(1).select_from(crm_timestamp_metadata_table).where(
            crm_timestamp_metadata_table.c.entity_name == entity_name,
            crm_timestamp_metadata_table.c.record_id
            == cast(record_id_column, String),
            crm_timestamp_metadata_table.c.field_name == field_name,
            crm_timestamp_metadata_table.c.convention
            == STANDARDIZED_TIMESTAMP_CONVENTION,
        )
    )


def timestamp_range_sql(
    entity_name: str,
    record_id_expression: str,
    timestamp_expression: str,
    field_name: str,
    start_parameter: str = "start_date",
    end_parameter: str = "end_date",
    standardized_start_parameter: str = "standardized_start_epoch",
    standardized_end_parameter: str = "standardized_end_epoch",
) -> str:
    marker = timestamp_marker_sql(
        entity_name,
        record_id_expression,
        field_name,
    )
    return f"""
        (
            (
                {marker}
                AND EXTRACT(EPOCH FROM {timestamp_expression})
                    >= :{standardized_start_parameter}
                AND EXTRACT(EPOCH FROM {timestamp_expression})
                    < :{standardized_end_parameter}
            )
            OR (
                NOT ({marker})
                AND {timestamp_expression} >= :{start_parameter}
                AND {timestamp_expression} < :{end_parameter}
            )
        )
    """


def timestamp_bound_sql(
    entity_name: str,
    record_id_expression: str,
    timestamp_expression: str,
    field_name: str,
    operator: Literal[">=", "<"],
    parameter: str,
    standardized_parameter: str,
) -> str:
    if operator not in {">=", "<"}:
        raise ValueError("Unsupported timestamp bound operator")
    marker = timestamp_marker_sql(
        entity_name,
        record_id_expression,
        field_name,
    )
    return f"""
        (
            (
                {marker}
                AND EXTRACT(EPOCH FROM {timestamp_expression})
                    {operator} :{standardized_parameter}
            )
            OR (
                NOT ({marker})
                AND {timestamp_expression} {operator} :{parameter}
            )
        )
    """


def timestamp_marker_sql(
    entity_name: str,
    record_id_expression: str,
    field_name: str,
) -> str:
    return f"""
        EXISTS (
            SELECT 1
            FROM public.crm_timestamp_metadata AS timestamp_metadata
            WHERE timestamp_metadata.entity_name = '{entity_name}'
              AND timestamp_metadata.record_id = {record_id_expression}::TEXT
              AND timestamp_metadata.field_name = '{field_name}'
              AND timestamp_metadata.convention = 'utc-v1'
        )
    """


def followup_schedule_marker_sql(alias: str = "followup") -> str:
    return f"""
        CASE WHEN {alias}.f_next_datetime IS NOT NULL THEN
            {timestamp_marker_sql(
                "public.follow_ups",
                f"{alias}.follow_id",
                "f_next_datetime",
            )}
        ELSE
            {timestamp_marker_sql(
                "public.follow_ups",
                f"{alias}.follow_id",
                "f_datetime",
            )}
        END
    """


def followup_schedule_range_sql(
    start_parameter: str,
    end_parameter: str,
    standardized_start_parameter: str,
    standardized_end_parameter: str,
    alias: str = "followup",
) -> str:
    return f"""
        (
            (
                {alias}.f_next_datetime IS NOT NULL
                AND {timestamp_range_sql(
                    "public.follow_ups",
                    f"{alias}.follow_id",
                    f"{alias}.f_next_datetime",
                    "f_next_datetime",
                    start_parameter,
                    end_parameter,
                    standardized_start_parameter,
                    standardized_end_parameter,
                )}
            )
            OR (
                {alias}.f_next_datetime IS NULL
                AND {timestamp_range_sql(
                    "public.follow_ups",
                    f"{alias}.follow_id",
                    f"{alias}.f_datetime",
                    "f_datetime",
                    start_parameter,
                    end_parameter,
                    standardized_start_parameter,
                    standardized_end_parameter,
                )}
            )
        )
    """


def timestamp_calendar_date_sql(
    entity_name: str,
    record_id_expression: str,
    timestamp_expression: str,
    field_name: str,
) -> str:
    marker = timestamp_marker_sql(
        entity_name,
        record_id_expression,
        field_name,
    )
    return f"""
        CASE WHEN {marker}
             THEN (
                 TO_TIMESTAMP(EXTRACT(EPOCH FROM {timestamp_expression}))
                 AT TIME ZONE 'Asia/Kolkata'
             )::DATE
             ELSE ({timestamp_expression})::DATE
        END
    """


def attach_timestamp_metadata(
    connection: Connection,
    entity_name: str,
    records: Iterable[Mapping[str, Any]],
    id_field: str,
    field_aliases: Mapping[str, Iterable[str]] | None = None,
) -> list[dict[str, Any]]:
    """Add field-level UTC markers to API records without changing legacy rows."""
    result = [dict(record) for record in records]
    if not isinstance(connection, Connection) or connection.dialect.name != "postgresql":
        for record in result:
            record["timestamp_metadata"] = {}
        return result

    record_ids = {
        timestamp_record_id(record[id_field])
        for record in result
        if record.get(id_field) is not None
    }
    if not record_ids:
        for record in result:
            record["timestamp_metadata"] = {}
        return result

    marker_rows = connection.execute(
        select(
            crm_timestamp_metadata_table.c.record_id,
            crm_timestamp_metadata_table.c.field_name,
        ).where(
            crm_timestamp_metadata_table.c.entity_name == entity_name,
            crm_timestamp_metadata_table.c.record_id.in_(record_ids),
            crm_timestamp_metadata_table.c.convention
            == STANDARDIZED_TIMESTAMP_CONVENTION,
        )
    ).all()
    markers: dict[str, set[str]] = {}
    for record_id, field_name in marker_rows:
        markers.setdefault(record_id, set()).add(field_name)

    aliases = {
        api_field: tuple(db_fields)
        for api_field, db_fields in (field_aliases or {}).items()
    }
    for record in result:
        marked = markers.get(
            timestamp_record_id(record.get(id_field)), set()
        )
        mapped_fields = {
            db_field
            for db_fields in aliases.values()
            for db_field in db_fields
        }
        fields = {
            api_field: STANDARDIZED_TIMESTAMP_CONVENTION
            for api_field, db_fields in aliases.items()
            if any(db_field in marked for db_field in db_fields)
        }
        fields.update({
            field: STANDARDIZED_TIMESTAMP_CONVENTION
            for field in marked
            if field not in mapped_fields
        })
        record["timestamp_metadata"] = fields
    return result


def timestamp_record_id(value: Any) -> str:
    """Build the sidecar key used by the PostgreSQL timestamp trigger."""
    if not isinstance(value, (dict, list, tuple)):
        return str(value)
    return json.dumps(value, sort_keys=True)
