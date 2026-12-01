"""Role-scoped lead email and delivery history routes."""

from datetime import datetime, timezone
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, insert, select

from backend.auth import current_user
from backend.date_time import (
    attach_timestamp_metadata,
    opt_in_utc_timestamp_metadata,
)
from backend.database import (
    email_history_table,
    engine,
    lead_assignments_table,
    leads_table,
    users_table,
)
from backend.email_provider import (
    EmailConfigurationError,
    EmailDeliveryError,
    send_email,
    smtp_settings,
)


router = APIRouter(prefix="/email", tags=["email"])
_EMAIL_PATTERN = re.compile(
    r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+"
    r"(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*"
    r"\.[A-Za-z]{2,}",
    re.ASCII,
)
_ADMIN_USER_TYPE_ID = 1
_SALES_PERSON_USER_TYPE_ID = 3


class EmailRecipient(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lead_id: int = Field(gt=0)
    email: str = Field(min_length=1, max_length=320)


class EmailSendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipients: list[EmailRecipient] = Field(min_length=1)
    subject: str = Field(min_length=1, max_length=998)
    description: str = Field(min_length=1, max_length=100000)


def _email_user(
    user: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    if user["user_type_id"] not in (
        _ADMIN_USER_TYPE_ID,
        _SALES_PERSON_USER_TYPE_ID,
    ):
        raise HTTPException(
            status_code=403,
            detail="Email access is limited to Admins and Sales Persons.",
        )
    return user


def _valid_email(value: str) -> bool:
    return len(value) <= 320 and _EMAIL_PATTERN.fullmatch(value) is not None


def _lead_statement(user: dict[str, Any]):
    statement = select(
        leads_table.c.lead_id,
        leads_table.c.name,
        leads_table.c.email,
    ).where(
        leads_table.c.email.is_not(None),
        func.trim(leads_table.c.email) != "",
    )
    if user["user_type_id"] == _SALES_PERSON_USER_TYPE_ID:
        statement = (
            statement
            .select_from(
                leads_table.join(
                    lead_assignments_table,
                    lead_assignments_table.c.lead_id
                    == leads_table.c.lead_id,
                )
            )
            .where(
                lead_assignments_table.c.user_id == user["user_id"],
                lead_assignments_table.c.unassigned_at.is_(None),
            )
            .distinct()
        )
    return statement.order_by(leads_table.c.name, leads_table.c.email)


@router.get("/leads")
def email_leads(
    user: dict[str, Any] = Depends(_email_user),
) -> dict[str, list[dict[str, Any]]]:
    """Return only email-bearing leads visible to the authenticated user."""
    with engine.connect() as connection:
        rows = connection.execute(_lead_statement(user)).mappings().all()
    return {
        "leads": [
            {
                "lead_id": row["lead_id"],
                "name": row["name"],
                "email": row["email"].strip(),
            }
            for row in rows
            if _valid_email(row["email"].strip())
        ]
    }


@router.get("/status")
def email_status(
    _user: dict[str, Any] = Depends(_email_user),
) -> dict[str, Any]:
    """Report provider readiness without returning any SMTP credentials."""
    try:
        smtp_settings()
    except EmailConfigurationError as error:
        return {"configured": False, "message": str(error)}
    return {"configured": True, "message": None}


def _verify_selected_leads(
    recipients: list[EmailRecipient],
    user: dict[str, Any],
) -> list[str]:
    normalized = [
        (recipient.lead_id, recipient.email.strip().lower())
        for recipient in recipients
    ]
    if any(not _valid_email(email) for _, email in normalized):
        raise HTTPException(status_code=422, detail="Invalid recipient email.")

    lead_ids = {lead_id for lead_id, _ in normalized}
    emails = {email for _, email in normalized}
    statement = select(
        leads_table.c.lead_id,
        func.lower(func.trim(leads_table.c.email)).label("email"),
    ).where(
        leads_table.c.lead_id.in_(lead_ids),
        func.lower(func.trim(leads_table.c.email)).in_(emails),
    )
    if user["user_type_id"] == _SALES_PERSON_USER_TYPE_ID:
        statement = statement.select_from(
            leads_table.join(
                lead_assignments_table,
                lead_assignments_table.c.lead_id == leads_table.c.lead_id,
            )
        ).where(
            lead_assignments_table.c.user_id == user["user_id"],
            lead_assignments_table.c.unassigned_at.is_(None),
        )
    with engine.connect() as connection:
        rows = connection.execute(statement).mappings().all()

    allowed = {(row["lead_id"], row["email"]) for row in rows}
    if any(pair not in allowed for pair in normalized):
        raise HTTPException(
            status_code=403,
            detail="One or more selected leads are not available.",
        )

    unique_emails: list[str] = []
    seen: set[str] = set()
    for _, email in normalized:
        if email not in seen:
            seen.add(email)
            unique_emails.append(email)
    return unique_emails


@router.post("/send")
def send_lead_email(
    request: EmailSendRequest,
    user: dict[str, Any] = Depends(_email_user),
) -> dict[str, Any]:
    """Send one separate message per validated recipient and record each result."""
    subject = request.subject.strip()
    description = request.description.strip()
    if not subject or "\r" in subject or "\n" in subject:
        raise HTTPException(
            status_code=422,
            detail="Subject is required and must be a single line.",
        )
    if not description:
        raise HTTPException(status_code=422, detail="Description is required.")

    recipients = _verify_selected_leads(request.recipients, user)
    try:
        settings = smtp_settings()
    except EmailConfigurationError as error:
        outcomes = [
            {
                "recipient_email": recipient_email,
                "status": "Failed",
                "error_details": str(error),
            }
            for recipient_email in recipients
        ]
    else:
        outcomes = []
        for recipient_email in recipients:
            status_value = "sent"
            error_details = None
            try:
                send_email(settings, recipient_email, subject, description)
            except EmailDeliveryError as error:
                status_value = "failed"
                error_details = str(error)

            outcomes.append(
                {
                    "recipient_email": recipient_email,
                    "status": status_value.title(),
                    "error_details": error_details,
                }
            )

    attempted_at = datetime.now(timezone.utc)
    with engine.begin() as connection:
        opt_in_utc_timestamp_metadata(connection)
        for outcome in outcomes:
            connection.execute(
                insert(email_history_table).values(
                    sender_user_id=user["user_id"],
                    recipient_email=outcome["recipient_email"],
                    subject=subject,
                    description=description,
                    status=str(outcome["status"]).lower(),
                    error_details=outcome["error_details"],
                    sent_at=attempted_at,
                )
            )

    sent_count = sum(outcome["status"] == "Sent" for outcome in outcomes)
    failed_count = len(outcomes) - sent_count
    return {
        "sent_count": sent_count,
        "failed_count": failed_count,
        "results": outcomes,
    }


@router.get("/history")
def email_history(
    user: dict[str, Any] = Depends(_email_user),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
) -> dict[str, Any]:
    """Return all Admin history or only the current Sales Person's history."""
    filters = []
    if user["user_type_id"] == _SALES_PERSON_USER_TYPE_ID:
        filters.append(email_history_table.c.sender_user_id == user["user_id"])

    statement = (
        select(
            email_history_table.c.email_history_id,
            email_history_table.c.recipient_email,
            email_history_table.c.subject,
            email_history_table.c.status,
            email_history_table.c.error_details,
            email_history_table.c.sent_at,
            users_table.c.first_name,
            users_table.c.last_name,
        )
        .select_from(
            email_history_table.join(
                users_table,
                users_table.c.user_id == email_history_table.c.sender_user_id,
            )
        )
        .where(*filters)
        .order_by(
            email_history_table.c.sent_at.desc(),
            email_history_table.c.email_history_id.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    count_statement = select(func.count()).select_from(email_history_table)
    if filters:
        count_statement = count_statement.where(*filters)

    with engine.connect() as connection:
        rows = connection.execute(statement).mappings().all()
        rows = attach_timestamp_metadata(
            connection,
            "public.email_history",
            rows,
            "email_history_id",
        )
        total_count = int(connection.execute(count_statement).scalar_one())

    total_pages = (total_count + page_size - 1) // page_size
    return {
        "history": [
            {
                "email_history_id": row["email_history_id"],
                "recipient_email": row["recipient_email"],
                "subject": row["subject"],
                "sent_by": " ".join(
                    value
                    for value in (row["first_name"], row["last_name"])
                    if value
                ),
                "sent_at": row["sent_at"],
                "timestamp_metadata": row.get("timestamp_metadata", {}),
                "status": str(row["status"]).title(),
                "error_details": row["error_details"],
            }
            for row in rows
        ],
        "current_page": page,
        "page_size": page_size,
        "total_count": total_count,
        "total_pages": total_pages,
        "has_next": page < total_pages,
        "has_previous": page > 1 and total_pages > 0,
    }
