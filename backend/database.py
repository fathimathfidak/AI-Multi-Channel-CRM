"""SQLAlchemy engine setup; no tables are declared or created here."""

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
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
