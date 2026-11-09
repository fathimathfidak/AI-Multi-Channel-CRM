"""Lead administration routes for the CRM backend."""

from datetime import datetime, timezone
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, inspect, select, update
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from backend.auth import admin_user
from backend.database import (
    engine,
    leads_table,
    market_sources_table,
    priority_table,
)
from backend.lead_phone_identity import (
    classify_lead_phone_rows,
)
from backend.whatsapp_phone import (
    canonicalize_legacy_phone,
    canonicalize_phone,
)


router = APIRouter(prefix="/admin", tags=["leads"])


class LeadResponse(BaseModel):
    lead_id: int
    company: str | None
    name: str | None
    email: str | None
    phone: str | None
    canonical_phone: str | None = None
    source: str | None
    message: str | None
    campaign_id: str | None
    location: str | None
    priority_id: int | None
    priority: str | None
    market_source_id: int | None
    created_at: datetime
    updated_at: datetime


class LeadUpdate(BaseModel):
    name: str | None = None
    company: str | None = None
    email: str | None = None
    phone: str | None = None
    market_source_id: int | None = None
    message: str | None = None
    campaign_id: str | None = None
    location: str | None = None
    priority_id: int | None = None


class LegacyPhoneIdentityReview(BaseModel):
    phone_snapshot: str = Field(min_length=1, max_length=100)
    evidence_reference: str = Field(min_length=1, max_length=512)
    verified_region: str | None = Field(default=None, min_length=2, max_length=2)


class UnlinkedWhatsAppMessageReview(BaseModel):
    lead_id: int
    evidence_reference: str = Field(min_length=1, max_length=512)


_EVIDENCE_REFERENCE = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._:/-]*",
    re.ASCII,
)


def _validate_evidence_reference(value: str) -> bool:
    return (
        _EVIDENCE_REFERENCE.fullmatch(value) is not None
        and ".." not in value
        and "://" not in value
    )


def _validate_lead_name(name: str | None) -> str | None:
    if name is None:
        return None
    trimmed_name = name.strip()
    if not trimmed_name:
        return None
    if not re.fullmatch(r"[^\W\d_]+(?: +[^\W\d_]+)*", trimmed_name):
        raise HTTPException(
            status_code=422,
            detail="Please enter a valid lead name using letters only.",
        )
    return trimmed_name


@router.post("/leads/{lead_id}/canonical-phone-review")
def review_legacy_lead_phone(
    lead_id: int,
    review: LegacyPhoneIdentityReview,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    """Set a legacy canonical identity only after an auditable admin review."""
    if not _validate_evidence_reference(review.evidence_reference):
        raise HTTPException(
            status_code=422,
            detail="Evidence reference must be an internal document key.",
        )
    verified_region = (
        review.verified_region.upper()
        if review.verified_region is not None
        else None
    )
    canonical_phone = canonicalize_legacy_phone(
        review.phone_snapshot,
        verified_region,
    )
    if canonical_phone is None:
        raise HTTPException(
            status_code=422,
            detail=(
                "Phone number is invalid or requires a verified country "
                "region."
            ),
        )

    try:
        with engine.begin() as connection:
            lead = connection.execute(
                text(
                    """
                    SELECT phone, canonical_phone
                    FROM public.leads
                    WHERE lead_id = :lead_id
                    """
                ),
                {"lead_id": lead_id},
            ).mappings().first()
            if lead is None:
                raise HTTPException(status_code=404, detail="Lead not found")
            if lead["phone"] != review.phone_snapshot:
                raise HTTPException(
                    status_code=409,
                    detail="Lead phone changed; reload and review it again.",
                )
            if (
                lead["canonical_phone"] is not None
                and lead["canonical_phone"] != canonical_phone
            ):
                raise HTTPException(
                    status_code=409,
                    detail="Lead already has a canonical phone identity.",
                )

            connection.execute(
                text(
                    """
                    SELECT pg_advisory_xact_lock(
                        hashtextextended(:canonical_phone, 0)
                    )
                    """
                ),
                {"canonical_phone": canonical_phone},
            )
            lead = connection.execute(
                text(
                    """
                    SELECT phone, canonical_phone
                    FROM public.leads
                    WHERE lead_id = :lead_id
                    FOR UPDATE
                    """
                ),
                {"lead_id": lead_id},
            ).mappings().first()
            if lead is None:
                raise HTTPException(status_code=404, detail="Lead not found")
            if lead["phone"] != review.phone_snapshot:
                raise HTTPException(
                    status_code=409,
                    detail="Lead phone changed; reload and review it again.",
                )
            if (
                lead["canonical_phone"] is not None
                and lead["canonical_phone"] != canonical_phone
            ):
                raise HTTPException(
                    status_code=409,
                    detail="Lead already has a canonical phone identity.",
                )
            other_leads = connection.execute(
                text(
                    """
                    SELECT lead_id, phone, canonical_phone
                    FROM public.leads
                    WHERE lead_id <> :lead_id
                    """
                ),
                {"lead_id": lead_id},
            ).all()
            match = classify_lead_phone_rows(
                other_leads,
                canonical_phone,
            )
            raw_phone_digits = re.sub(r"[ ().-]+", "", review.phone_snapshot)
            same_legacy_number = any(
                row[1] == review.phone_snapshot
                or (
                    isinstance(row[1], str)
                    and not row[1].strip().startswith("+")
                    and re.sub(r"[ ().-]+", "", row[1].strip())
                    == raw_phone_digits
                )
                for row in other_leads
            )
            if match.status != "not_found" or same_legacy_number:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "Canonical phone matches another lead or unresolved "
                        "legacy identity; resolve the collision before review."
                    ),
                )

            result = connection.execute(
                text(
                    """
                    SELECT public.apply_lead_canonical_phone_review(
                        :lead_id,
                        :phone_snapshot,
                        :canonical_phone,
                        :verified_region,
                        :evidence_reference,
                        :reviewer_user_id
                    )
                    """
                ),
                {
                    "lead_id": lead_id,
                    "phone_snapshot": review.phone_snapshot,
                    "canonical_phone": canonical_phone,
                    "verified_region": verified_region,
                    "evidence_reference": review.evidence_reference,
                    "reviewer_user_id": user["user_id"],
                },
            ).scalar_one()
            if result not in {"verified", "already_verified"}:
                raise HTTPException(
                    status_code=409,
                    detail="Lead already has a canonical phone identity.",
                )
    except IntegrityError as error:
        raise HTTPException(
            status_code=409,
            detail="Canonical phone identity already belongs to another lead.",
        ) from error
    return {
        "status": result,
        "lead_id": lead_id,
        "canonical_phone": canonical_phone,
    }


@router.post(
    "/whatsapp/unlinked-messages/{message_id}/reconcile",
)
def reconcile_unlinked_whatsapp_message(
    message_id: str,
    review: UnlinkedWhatsAppMessageReview,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    """Link an exact, verified inbound sender and preserve a truthful history."""
    if not _validate_evidence_reference(review.evidence_reference):
        raise HTTPException(
            status_code=422,
            detail="Evidence reference must be an internal document key.",
        )
    with engine.begin() as connection:
        lead = connection.execute(
            text(
                """
                SELECT lead_id
                FROM public.leads
                WHERE lead_id = :lead_id
                FOR SHARE
                """
            ),
            {"lead_id": review.lead_id},
        ).first()
        if lead is None:
            raise HTTPException(status_code=404, detail="Lead not found.")
        event = connection.execute(
            text(
                """
                SELECT lead_id, provider_event_at, received_at
                FROM public.whatsapp_processed_messages
                WHERE message_id = :message_id
                FOR UPDATE
                """
            ),
            {"message_id": message_id},
        ).mappings().first()
        if event is None:
            raise HTTPException(
                status_code=404,
                detail="Verified inbound message was not found.",
            )
        if event["lead_id"] is not None:
            raise HTTPException(
                status_code=409,
                detail="Inbound message is already linked.",
            )

        outcome = connection.execute(
            text(
                """
                SELECT public.reconcile_verified_whatsapp_message(
                    :message_id,
                    :lead_id,
                    :evidence_reference,
                    :reviewer_user_id
                )
                """
            ),
            {
                "message_id": message_id,
                "lead_id": review.lead_id,
                "evidence_reference": review.evidence_reference,
                "reviewer_user_id": user["user_id"],
            },
        ).scalar_one()
        if outcome != "reconciled":
            status_code = 404 if outcome == "not_found" else 409
            raise HTTPException(
                status_code=status_code,
                detail=f"Inbound message reconciliation failed: {outcome}.",
            )

        event_at = event["provider_event_at"] or event["received_at"]
        if event_at.tzinfo is not None:
            event_at = event_at.astimezone(timezone.utc).replace(tzinfo=None)
        connection.execute(
            text(
                """
                INSERT INTO public.lead_messages (
                    messages,
                    message_datetime,
                    message_lead_id,
                    message_sales_person_id
                )
                VALUES (
                    :message_text,
                    :message_datetime,
                    :lead_id,
                    NULL
                )
                """
            ),
            {
                "message_text": (
                    "[Previously received WhatsApp message; original content "
                    "was not retained while identity was unresolved.]"
                ),
                "message_datetime": event_at,
                "lead_id": review.lead_id,
            },
        )

    return {"status": "reconciled", "lead_id": review.lead_id}


@router.get("/whatsapp/unlinked-messages")
def admin_unlinked_whatsapp_messages(
    _user: dict[str, Any] = Depends(admin_user),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=50),
) -> dict[str, Any]:
    """List only verified inbound metadata needed for admin reconciliation."""
    with engine.connect() as connection:
        total_count = connection.execute(
            text(
                """
                SELECT count(*)
                FROM public.whatsapp_processed_messages
                WHERE direction = 'inbound'
                  AND signature_verified IS TRUE
                  AND lead_id IS NULL
                  AND sender_e164 IS NOT NULL
                """
            )
        ).scalar_one()
        rows = connection.execute(
            text(
                """
                SELECT message_id, sender_e164, message_type,
                       opt_out_detected, provider_event_at, ingested_at
                FROM public.whatsapp_processed_messages
                WHERE direction = 'inbound'
                  AND signature_verified IS TRUE
                  AND lead_id IS NULL
                  AND sender_e164 IS NOT NULL
                ORDER BY COALESCE(provider_event_at, ingested_at) DESC,
                         message_id DESC
                OFFSET :offset
                LIMIT :limit
                """
            ),
            {
                "offset": (page - 1) * page_size,
                "limit": page_size,
            },
        ).mappings().all()
    total_pages = (total_count + page_size - 1) // page_size
    return {
        "messages": [dict(row) for row in rows],
        "current_page": page,
        "page_size": page_size,
        "total_count": total_count,
        "total_pages": total_pages,
        "has_next": page < total_pages,
        "has_previous": page > 1 and total_pages > 0,
    }


@router.get("/leads")
def admin_leads(
    _user: dict[str, Any] = Depends(admin_user),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=50),
) -> dict[str, Any]:
    """Return the latest leads for an authenticated administrator."""
    count_statement = select(
        func.count(leads_table.c.lead_id),
    ).select_from(leads_table)
    lead_columns = [
        leads_table.c.lead_id,
        leads_table.c.company,
        leads_table.c.name,
        leads_table.c.email,
        leads_table.c.phone,
        leads_table.c.message,
        leads_table.c.campaign_id,
        leads_table.c.location,
        leads_table.c.priority_id,
        leads_table.c.market_source_id,
        leads_table.c.created_at,
        leads_table.c.updated_at,
    ]
    available_columns = {
        column["name"]
        for column in inspect(engine).get_columns("leads", schema="public")
    }
    if "canonical_phone" in available_columns:
        lead_columns.append(leads_table.c.canonical_phone)
    lead_statement = (
        select(
            *lead_columns,
            market_sources_table.c.name.label("source_name"),
            priority_table.c.name.label("priority_name"),
        )
        .select_from(
            leads_table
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
        .order_by(leads_table.c.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    with engine.connect() as connection:
        total_count = int(connection.execute(count_statement).scalar_one())
        rows = connection.execute(lead_statement).mappings().all()

    total_pages = (total_count + page_size - 1) // page_size
    return {
        "leads": [
            LeadResponse(
                **{
                    key: row[key]
                    for key in (
                        "lead_id",
                        "company",
                        "name",
                        "email",
                        "phone",
                        "message",
                        "campaign_id",
                        "location",
                        "priority_id",
                        "market_source_id",
                        "created_at",
                        "updated_at",
                    )
                    if key in row
                },
                canonical_phone=row.get("canonical_phone"),
                source=row["source_name"],
                priority=row["priority_name"],
            ).model_dump(mode="json")
            for row in rows
        ],
        "current_page": page,
        "page_size": page_size,
        "total_count": total_count,
        "total_pages": total_pages,
        "has_next": page < total_pages,
        "has_previous": page > 1 and total_pages > 0,
    }


@router.get("/lead-options")
def admin_lead_options(
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, list[dict[str, Any]]]:
    """Return the existing source and priority choices for lead forms."""
    with engine.connect() as connection:
        sources = connection.execute(
            select(market_sources_table).order_by(
                market_sources_table.c.market_source_id,
            )
        ).mappings().all()
        priorities = connection.execute(
            select(priority_table).order_by(priority_table.c.priority_id)
        ).mappings().all()
    return {
        "market_sources": [dict(row) for row in sources],
        "priorities": [dict(row) for row in priorities],
    }


@router.patch("/leads/{lead_id}")
def update_admin_lead(
    lead_id: int,
    changes: LeadUpdate,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    """Update editable fields on one CRM lead."""
    values = changes.model_dump(exclude_unset=True)
    if "name" in values:
        values["name"] = _validate_lead_name(values["name"])
    if "phone" in values:
        supplied_phone = values["phone"]
        if supplied_phone is None:
            values["canonical_phone"] = None
        else:
            canonical_phone = canonicalize_phone(supplied_phone)
            if canonical_phone is None:
                raise HTTPException(
                    status_code=422,
                    detail="Please enter a valid international phone number.",
                )
            values["phone"] = canonical_phone
            values["canonical_phone"] = canonical_phone
    if "market_source_id" in values and values["market_source_id"] is not None:
        source_exists = select(market_sources_table.c.market_source_id).where(
            market_sources_table.c.market_source_id
            == values["market_source_id"]
        )
        with engine.connect() as connection:
            if connection.execute(source_exists).first() is None:
                raise HTTPException(
                    status_code=422, detail="Invalid market source")
    if "priority_id" in values and values["priority_id"] is not None:
        priority_exists = select(priority_table.c.priority_id).where(
            priority_table.c.priority_id == values["priority_id"]
        )
        with engine.connect() as connection:
            if connection.execute(priority_exists).first() is None:
                raise HTTPException(status_code=422, detail="Invalid priority")

    values["updated_at"] = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        with engine.begin() as connection:
            if values.get("canonical_phone") is not None:
                connection.execute(
                    text(
                        """
                        SELECT pg_advisory_xact_lock(
                            hashtextextended(:canonical_phone, 0)
                        )
                        """
                    ),
                    {"canonical_phone": values["canonical_phone"]},
                )
                existing_leads = connection.execute(
                    select(
                        leads_table.c.lead_id,
                        leads_table.c.phone,
                        leads_table.c.canonical_phone,
                    )
                ).all()
                match = classify_lead_phone_rows(
                    existing_leads,
                    values["canonical_phone"],
                    exclude_lead_id=lead_id,
                )
                if match.status != "not_found":
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            "Phone number already belongs to another lead "
                            "or matches unresolved legacy data."
                        ),
                    )
                unresolved_stop = connection.execute(
                    text(
                        """
                        SELECT EXISTS (
                            SELECT 1
                            FROM public.whatsapp_processed_messages
                            WHERE direction = 'inbound'
                              AND signature_verified IS TRUE
                              AND lead_id IS NULL
                              AND opt_out_detected IS TRUE
                              AND sender_e164 = :sender_e164
                        )
                        """
                    ),
                    {"sender_e164": values["canonical_phone"][1:]},
                ).scalar_one()
                if unresolved_stop:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            "An unlinked WhatsApp STOP event requires "
                            "review before assigning this phone identity."
                        ),
                    )
            result = connection.execute(
                update(leads_table)
                .where(leads_table.c.lead_id == lead_id)
                .values(**values)
            )
            if result.rowcount != 1:
                raise HTTPException(status_code=404, detail="Lead not found")
    except IntegrityError as error:
        raise HTTPException(
            status_code=409,
            detail="Phone number already belongs to another lead.",
        ) from error
    return {"updated": True, "lead_id": lead_id}


@router.delete("/leads/{lead_id}")
def delete_admin_lead(
    lead_id: int,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    """Delete one CRM lead for an authenticated administrator."""
    with engine.begin() as connection:
        result = connection.execute(
            delete(leads_table).where(leads_table.c.lead_id == lead_id)
        )
        if result.rowcount != 1:
            raise HTTPException(status_code=404, detail="Lead not found")
    return {"deleted": True, "lead_id": lead_id}
