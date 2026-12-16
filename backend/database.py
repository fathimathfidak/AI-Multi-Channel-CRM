"""SQLAlchemy engine setup; no tables are declared or created here."""

from sqlalchemy import (
    BigInteger,
    Column,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    text,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.dialects.postgresql import JSONB

from backend.config import database_url
from sqlalchemy import DateTime, Float
from datetime import datetime


class Base(DeclarativeBase):
    """Base reserved for future CRM models."""


engine = create_engine(database_url(), pool_pre_ping=True)


# This describes the existing table for SELECT/INSERT statements only. It is
# intentionally not registered as a migration model and is never created.
metadata = MetaData()
users_table = Table(
    "users",
    metadata,
    Column("user_id", Integer, primary_key=True),
    Column("first_name", String),
    Column("last_name", String),
    Column("email", String),
    Column("phone", String),
    Column("password", Text),
    Column("user_type_id", Integer),
    Column("status", Integer),
    Column("created_at"),
    Column("updated_at"),
    Column("created_by", Integer),
    Column("updated_by", Integer),
)
business_manager_assignments_table = Table(
    "business_manager_assignments",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("business_manager_id", Integer, ForeignKey("users.user_id")),
    Column("sales_person_id", Integer, ForeignKey("users.user_id")),
    Column("assigned_type_id", Integer),
    Column("assigned_at"),
    Column("unassigned_at"),
    Column("comments", Text),
)
lead_assignments_table = Table(
    "lead_assignments",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("lead_id", Integer),
    Column("user_id", Integer, ForeignKey("users.user_id")),
    Column("assigned_type_id", Integer),
    Column("assigned_at"),
    Column("unassigned_at"),
    Column("comments", Text),
)
user_types_table = Table(
    "user_types",
    metadata,
    Column("user_type_id", Integer, primary_key=True),
    Column("name", String),
)
market_sources_table = Table(
    "market_sources",
    metadata,
    Column("market_source_id", Integer, primary_key=True),
    Column("name", String),
)
priority_table = Table(
    "priority",
    metadata,
    Column("priority_id", Integer, primary_key=True),
    Column("name", String),
)
task_types_table = Table(
    "task_types",
    metadata,
    Column("task_type_id", Integer, primary_key=True),
    Column("name", String),
)
tasks_table = Table(
    "tasks",
    metadata,
    Column("task_id", Integer, primary_key=True),
    Column("assigned_to", JSONB),
    Column("title", String),
    Column("description", Text),
    Column("task_type", Integer, ForeignKey("task_types.task_type_id")),
    Column("priority", Integer, ForeignKey("priority.priority_id")),
    Column("status", Integer),
    Column("created_at"),
    Column("completed_at"),
    Column("assigned_by", Integer, ForeignKey("users.user_id")),
)
notification_table = Table(
    "notification_table",
    metadata,
    Column("n_id", Integer, primary_key=True),
    Column("sales_person_id", Integer, ForeignKey("users.user_id")),
    Column("lead_id", Integer, ForeignKey("leads.lead_id"), nullable=True),
    Column("task_id", Integer, ForeignKey("tasks.task_id"), nullable=True),
    Column("follow_up_id", Integer, ForeignKey(
        "follow_ups.follow_id"), nullable=True),
    Column("assignment_reminder_id", BigInteger, ForeignKey(
        "lead_assignment_reminders.reminder_id"), nullable=True),
    Column("created_datetime"),
    Column("title", String),
    Column("message", Text),
    Column("type", Integer),
    Column("is_read"),
    Column("read_at"),
)
assignment_reminders_table = Table(
    "lead_assignment_reminders",
    metadata,
    Column("reminder_id", BigInteger, primary_key=True),
    Column("assignment_id", Integer, ForeignKey(
        "lead_assignments.id"), nullable=False),
    Column("lead_id", Integer, ForeignKey("leads.lead_id"), nullable=False),
    Column("sales_person_id", Integer, ForeignKey(
        "users.user_id"), nullable=False),
    Column("stage_key", Text, nullable=False),
    Column("due_at", DateTime, nullable=False),
    Column("status", Text, nullable=False),
    Column("created_at", DateTime, nullable=False),
    Column("delivered_at", DateTime),
)
notification_types_table = Table(
    "notification_types",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String),
)
market_types_table = Table(
    "market_types",
    metadata,
    Column("market_type_id", Integer, primary_key=True),
    Column("name", String),
)
leads_table = Table(
    "leads",
    metadata,
    Column("lead_id", Integer, primary_key=True),
    Column(
        "assigned_to_salesperson_id",
        Integer,
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=True,
    ),
    Column("company", String),
    Column("name", String),
    Column("email", String),
    Column("phone", String),
    Column("canonical_phone", String(16)),
    Column("source", String),
    Column("message", Text),
    Column("campaign_id", String),
    Column("location", String),
    Column("priority_id", Integer, ForeignKey("priority.priority_id")),
    Column("market_source_id", Integer, ForeignKey(
        "market_sources.market_source_id")),
    Column("meta_leadgen_id", String, unique=True),
    Column("created_at"),
    Column("updated_at"),
)
follow_ups_table = Table(
    "follow_ups",
    metadata,
    Column("follow_id", Integer, primary_key=True),
    Column("f_lead_id", Integer, ForeignKey("leads.lead_id")),
    Column("f_datetime"),
    Column("f_type", Integer, ForeignKey("follow_up_types.follow_up_type_id")),
    Column("f_status", Integer, ForeignKey(
        "follow_up_status.follow_up_status_id")),
    Column("f_notes", Text, nullable=True),
    Column("f_next_datetime", nullable=True),
    Column("f_purpose", Integer, ForeignKey(
        "follow_up_purpose.follow_up_purpose_id")),
    Column("created_by", Integer, ForeignKey("users.user_id")),
    Column("f_created_at"),
)
follow_up_types_table = Table(
    "follow_up_types",
    metadata,
    Column("follow_up_type_id", Integer, primary_key=True),
    Column("name", String),
)
follow_up_status_table = Table(
    "follow_up_status",
    metadata,
    Column("follow_up_status_id", Integer, primary_key=True),
    Column("name", String),
)
follow_up_purpose_table = Table(
    "follow_up_purpose",
    metadata,
    Column("follow_up_purpose_id", Integer, primary_key=True),
    Column("name", String),
)

call_sessions_table = Table(
    "call_sessions",
    metadata,
    Column("call_session_id", String(128), primary_key=True),
    Column(
        "lead_id",
        Integer,
        ForeignKey("leads.lead_id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column(
        "user_id",
        Integer,
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("phone_number", String(64), nullable=False),
    Column("initiated_at", DateTime(timezone=True), nullable=False),
    Column("ended_at", DateTime(timezone=True)),
    Column("session_status", String(20), nullable=False),
    Column("call_state", String(20), nullable=False),
    Column(
        "created_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    ),
    UniqueConstraint(
        "call_session_id",
        "lead_id",
        name="uq_call_sessions_session_lead",
    ),
    CheckConstraint(
        "session_status IN ('initiated', 'ringing', 'active', 'ended', 'unknown')",
        name="ck_call_sessions_status",
    ),
)
Index(
    "ix_call_sessions_lead_initiated",
    call_sessions_table.c.lead_id,
    call_sessions_table.c.initiated_at.desc(),
)

call_recordings_table = Table(
    "call_recordings",
    metadata,
    Column("recording_id", String(36), primary_key=True),
    Column("lead_id", Integer, nullable=False),
    Column("call_session_id", String(128), nullable=False),
    Column(
        "uploaded_by_user_id",
        Integer,
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("client_recording_id", String(64), nullable=False),
    Column("original_filename", String(255), nullable=False),
    Column("storage_key", String(128), nullable=False, unique=True),
    Column("mime_type", String(100), nullable=False),
    Column("file_size_bytes", BigInteger, nullable=False),
    Column("duration_ms", BigInteger),
    Column("recorded_at", DateTime(timezone=True)),
    Column(
        "uploaded_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    ),
    Column("file_checksum", String(64), nullable=False, unique=True),
    Column("upload_status", String(20), nullable=False),
    Column("association_status", String(30), nullable=False),
    ForeignKeyConstraint(
        ["call_session_id", "lead_id"],
        ["call_sessions.call_session_id", "call_sessions.lead_id"],
        ondelete="CASCADE",
        name="fk_call_recordings_session_lead",
    ),
    UniqueConstraint(
        "call_session_id",
        "client_recording_id",
        name="uq_call_recordings_session_client_id",
    ),
    CheckConstraint(
        "upload_status IN ('uploaded', 'missing')",
        name="ck_call_recordings_upload_status",
    ),
    CheckConstraint(
        "association_status IN ('matched', 'pending_confirmation')",
        name="ck_call_recordings_association_status",
    ),
    CheckConstraint("file_size_bytes > 0", name="ck_call_recordings_file_size"),
    CheckConstraint(
        "duration_ms IS NULL OR duration_ms >= 0",
        name="ck_call_recordings_duration",
    ),
)
Index(
    "ix_call_recordings_lead_recorded",
    call_recordings_table.c.lead_id,
    call_recordings_table.c.recorded_at.desc(),
)
Index(
    "ix_call_recordings_session",
    call_recordings_table.c.call_session_id,
)

google_business_accounts_table = Table(
    "google_business_accounts",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("user_id", Integer, ForeignKey("users.user_id"), unique=True, nullable=False),
    Column("access_token", Text, nullable=False),
    Column("refresh_token", Text, nullable=True),
    Column("account_id", String, nullable=True),
    Column("location_id", String, nullable=True),
    Column("location_name", String, nullable=True),
    Column("updated_at", DateTime, default=datetime.utcnow),
)

google_reviews_table = Table(
    "google_reviews",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("user_id", Integer, ForeignKey("users.user_id"), nullable=False),
    Column("review_id", String, unique=True, nullable=False),
    Column("reviewer_name", String, nullable=False),
    Column("reviewer_photo_url", Text, nullable=True),
    Column("star_rating", Float, nullable=False),
    Column("comment", Text, nullable=True),
    Column("review_created_at", DateTime, nullable=True),
    Column("synced_at", DateTime, default=datetime.utcnow),
)
email_history_table = Table(
    "email_history",
    metadata,
    Column("email_history_id", BigInteger, primary_key=True),
    Column("sender_user_id", Integer, ForeignKey("users.user_id"), nullable=False),
    Column("recipient_email", String(320), nullable=False),
    Column("subject", Text, nullable=False),
    Column("description", Text, nullable=False),
    Column("status", String(10), nullable=False),
    Column("error_details", Text),
    Column("sent_at", DateTime(timezone=True), nullable=False),
)
crm_timestamp_metadata_table = Table(
    "crm_timestamp_metadata",
    metadata,
    Column("entity_name", String, primary_key=True),
    Column("record_id", String, primary_key=True),
    Column("field_name", String, primary_key=True),
    Column("convention", String, nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False),
)
