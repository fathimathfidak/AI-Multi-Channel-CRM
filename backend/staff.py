"""Role-scoped staff endpoints for Business Managers and Sales Persons."""

from datetime import datetime, timezone
import os
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
import requests
from sqlalchemy import func, select, text

from backend.auth import business_manager_user, sales_person_user
from backend.database import (
    business_manager_assignments_table,
    engine,
    lead_assignments_table,
    leads_table,
    market_sources_table,
    priority_table,
    users_table,
)


router = APIRouter(prefix="/staff", tags=["staff"])
OUTGOING_MESSAGE_MARKER = "[[crm-sales-person-outgoing-v1]]"
WHATSAPP_REQUEST_TIMEOUT_SECONDS = 15


class WhatsAppReply(BaseModel):
    message: str = Field(min_length=1, max_length=4096)


def _person_response(row: Any) -> dict[str, Any]:
    return {
        "user_id": row["user_id"],
        "first_name": row["first_name"],
        "last_name": row["last_name"],
        "email": row["email"],
        "phone": row["phone"],
        "user_type_id": row["user_type_id"],
        "status": row.get("status", 1),
    }


def _lead_response(row: Any) -> dict[str, Any]:
    return {
        "lead_id": row["lead_id"],
        "company": row["company"],
        "name": row["name"],
        "email": row["email"],
        "phone": row["phone"],
        "source": row["source"],
        "message": row["message"],
        "campaign_id": row["campaign_id"],
        "location": row["location"],
        "priority_id": row["priority_id"],
        "market_source_id": row["market_source_id"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _active_manager_assignment(business_manager_id: int, sales_person_id: int):
    return select(business_manager_assignments_table.c.id).where(
        business_manager_assignments_table.c.business_manager_id
        == business_manager_id,
        business_manager_assignments_table.c.sales_person_id
        == sales_person_id,
        business_manager_assignments_table.c.unassigned_at.is_(None),
    )


@router.get("/business-manager/me")
def business_manager_me(
    user: dict[str, Any] = Depends(business_manager_user),
) -> dict[str, Any]:
    return {"user": _person_response(user)}


@router.get("/business-manager/sales-persons")
def business_manager_sales_persons(
    user: dict[str, Any] = Depends(business_manager_user),
) -> dict[str, list[dict[str, Any]]]:
    statement = (
        select(users_table)
        .select_from(
            business_manager_assignments_table
            .join(
                users_table,
                business_manager_assignments_table.c.sales_person_id
                == users_table.c.user_id,
            )
        )
        .where(
            business_manager_assignments_table.c.business_manager_id
            == user["user_id"],
            business_manager_assignments_table.c.unassigned_at.is_(None),
            users_table.c.user_type_id == 3,
            users_table.c.status == 1,
        )
        .order_by(users_table.c.first_name, users_table.c.last_name)
    )
    with engine.connect() as connection:
        rows = connection.execute(statement).mappings().all()
        lead_rows = connection.execute(select(
            lead_assignments_table.c.user_id,
        ).where(
            lead_assignments_table.c.unassigned_at.is_(None),
        )).all()
    lead_counts: dict[int, int] = {}
    for row in lead_rows:
        lead_counts[row[0]] = lead_counts.get(row[0], 0) + 1
    return {
        "sales_persons": [
            {
                **_person_response(row),
                "lead_count": lead_counts.get(row["user_id"], 0),
            }
            for row in rows
        ]
    }


@router.get("/business-manager/sales-persons/{sales_person_id}/leads")
def business_manager_sales_person_leads(
    sales_person_id: int,
    user: dict[str, Any] = Depends(business_manager_user),
) -> dict[str, list[dict[str, Any]]]:
    statement = (
        select(leads_table)
        .select_from(
            business_manager_assignments_table
            .join(
                lead_assignments_table,
                business_manager_assignments_table.c.sales_person_id
                == lead_assignments_table.c.user_id,
            )
            .join(
                leads_table,
                lead_assignments_table.c.lead_id == leads_table.c.lead_id,
            )
        )
        .where(
            business_manager_assignments_table.c.business_manager_id
            == user["user_id"],
            business_manager_assignments_table.c.sales_person_id
            == sales_person_id,
            business_manager_assignments_table.c.unassigned_at.is_(None),
            lead_assignments_table.c.user_id == sales_person_id,
            lead_assignments_table.c.unassigned_at.is_(None),
        )
        .order_by(leads_table.c.created_at.desc())
    )
    with engine.connect() as connection:
        manager_assignment = connection.execute(
            _active_manager_assignment(user["user_id"], sales_person_id)
        ).first()
        if manager_assignment is None:
            raise HTTPException(
                status_code=404, detail="Sales Person not assigned")
        rows = connection.execute(statement).mappings().all()
    return {"leads": [_lead_response(row) for row in rows]}


@router.get("/sales-person/me")
def sales_person_me(
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, Any]:
    return {"user": _person_response(user)}


@router.get("/sales-person/leads")
def sales_person_leads(
    user: dict[str, Any] = Depends(sales_person_user),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=50),
) -> dict[str, Any]:
    statement = (
        select(
            leads_table,
            market_sources_table.c.name.label("source_name"),
            priority_table.c.name.label("priority_name"),
        )
        .select_from(
            lead_assignments_table.join(
                leads_table,
                lead_assignments_table.c.lead_id == leads_table.c.lead_id,
            )
            .outerjoin(
                market_sources_table,
                leads_table.c.market_source_id
                == market_sources_table.c.market_source_id,
            )
            .outerjoin(
                priority_table,
                leads_table.c.priority_id == priority_table.c.priority_id,
            )
        )
        .where(
            lead_assignments_table.c.user_id == user["user_id"],
            lead_assignments_table.c.unassigned_at.is_(None),
        )
        .distinct()
        .order_by(leads_table.c.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    count_statement = (
        select(func.count(func.distinct(leads_table.c.lead_id)))
        .select_from(
            lead_assignments_table.join(
                leads_table,
                lead_assignments_table.c.lead_id == leads_table.c.lead_id,
            )
        )
        .where(
            lead_assignments_table.c.user_id == user["user_id"],
            lead_assignments_table.c.unassigned_at.is_(None),
        )
    )
    with engine.connect() as connection:
        total_count = int(connection.execute(count_statement).scalar_one())
        rows = connection.execute(statement).mappings().all()
    total_pages = (total_count + page_size - 1) // page_size
    return {
        "leads": [
            {
                **_lead_response(row),
                "source": row["source_name"],
                "priority": row["priority_name"],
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


@router.get("/sales-person/leads/{lead_id}/messages")
def sales_person_lead_messages(
    lead_id: int,
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, list[dict[str, Any]]]:
    statement = text(
        """
        SELECT lead_messages.messages, lead_messages.message_datetime
        FROM public.lead_assignments AS assignment
        JOIN public.leads AS lead
            ON lead.lead_id = assignment.lead_id
        LEFT JOIN public.lead_messages AS lead_messages
            ON lead_messages.message_lead_id = lead.lead_id
        WHERE assignment.lead_id = :lead_id
            AND assignment.user_id = :sales_person_id
            AND assignment.unassigned_at IS NULL
        ORDER BY lead_messages.message_datetime ASC
        """
    )
    with engine.connect() as connection:
        rows = connection.execute(
            statement,
            {"lead_id": lead_id, "sales_person_id": user["user_id"]},
        ).mappings().all()
    if not rows:
        raise HTTPException(status_code=404, detail="Lead not assigned")
    return {
        "messages": [
            {
                "message": row["messages"].removeprefix(
                    OUTGOING_MESSAGE_MARKER
                ),
                "message_datetime": row["message_datetime"],
                "is_outgoing": row["messages"].startswith(
                    OUTGOING_MESSAGE_MARKER
                ),
            }
            for row in rows
            if row["messages"] is not None
        ]
    }


@router.post("/sales-person/leads/{lead_id}/messages")
def send_sales_person_lead_message(
    lead_id: int,
    reply: WhatsAppReply,
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, Any]:
    message = reply.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="Message cannot be blank")

    with engine.connect() as connection:
        lead = connection.execute(
            text(
                """
                SELECT lead.phone
                FROM public.lead_assignments AS assignment
                JOIN public.leads AS lead
                    ON lead.lead_id = assignment.lead_id
                WHERE assignment.lead_id = :lead_id
                    AND assignment.user_id = :sales_person_id
                    AND assignment.unassigned_at IS NULL
                LIMIT 1
                """
            ),
            {"lead_id": lead_id, "sales_person_id": user["user_id"]},
        ).mappings().first()
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not assigned")

    phone = re.sub(r"[\s()+.-]", "", lead["phone"] or "")
    if not phone.isdigit() or not 11 <= len(phone) <= 15:
        raise HTTPException(
            status_code=422,
            detail="Lead does not have a valid WhatsApp phone number",
        )

    phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
    access_token = os.getenv("WHATSAPP_ACCESS_TOKEN")
    if not phone_number_id or not access_token:
        raise HTTPException(
            status_code=503,
            detail="WhatsApp Cloud API is not configured",
        )

    api_version = os.getenv("WHATSAPP_GRAPH_API_VERSION", "v23.0")
    try:
        response = requests.post(
            f"https://graph.facebook.com/{api_version}/"
            f"{phone_number_id}/messages",
            headers={"Authorization": f"Bearer {access_token}"},
            json={
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": phone,
                "type": "text",
                "text": {"preview_url": False, "body": message},
            },
            timeout=WHATSAPP_REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as error:
        raise HTTPException(
            status_code=502,
            detail="Could not connect to WhatsApp",
        ) from error
    if not response.ok:
        raise HTTPException(
            status_code=502,
            detail="WhatsApp could not send this message",
        )

    message_datetime = datetime.now(timezone.utc).replace(tzinfo=None)
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO public.lead_messages
                    (messages, message_datetime, message_lead_id,
                     message_sales_person_id)
                VALUES
                    (:message, :message_datetime, :lead_id, :sales_person_id)
                """
            ),
            {
                "message": f"{OUTGOING_MESSAGE_MARKER}{message}",
                "message_datetime": message_datetime,
                "lead_id": lead_id,
                "sales_person_id": user["user_id"],
            },
        )

    return {
        "message": message,
        "message_datetime": message_datetime,
        "is_outgoing": True,
    }
