"""Lead administration routes for the CRM backend."""

from datetime import date, datetime, timezone
import re
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import case, delete, func, inspect, select, update
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from backend.auth import (
    ACTIVE_STATUS,
    SALES_PERSON_USER_TYPE_ID,
    admin_user,
)
from backend.date_time import (
    attach_timestamp_metadata,
    opt_in_utc_timestamp_metadata,
    opt_in_utc_timestamp_metadata_cursor,
    utc_now_naive,
)
from backend.database import (
    engine,
    lead_assignments_table,
    leads_table,
    market_sources_table,
    priority_table,
    users_table,
)
from backend.lead_filters import build_lead_filter_conditions
from backend.lead_assignment import (
    LeadAssignmentError,
    assign_lead_and_notify,
)
from backend.lead_phone_identity import (
    classify_lead_phone_rows,
    find_lead_by_canonical_phone,
    lock_canonical_phone,
)
from backend.lead_scoring.v1.service import refresh_lead_safely
from backend.whatsapp_phone import (
    canonicalize_legacy_phone,
    canonicalize_phone,
)


router = APIRouter(prefix="/admin", tags=["leads"])
MANUAL_LEAD_SOURCE_NAME = "Manual Lead imports"


class LeadResponse(BaseModel):
    lead_id: int
    company: str | None
    name: str | None
    email: str | None
    phone: str | None
    canonical_phone: str | None = None
    assigned_to_salesperson_id: int | None = None
    assigned_to_name: str | None = None
    assigned_to_is_active: bool | None = None
    source: str | None
    message: str | None
    campaign_id: str | None
    location: str | None
    priority_id: int | None
    priority: str | None
    market_source_id: int | None
    created_at: datetime
    updated_at: datetime
    timestamp_metadata: dict[str, str] = Field(default_factory=dict)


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


class ManualLeadCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    company: str | None = Field(default=None, max_length=255)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=100)
    message: str | None = Field(default=None, max_length=10000)
    campaign_id: str | None = Field(default=None, max_length=255)
    location: str | None = Field(default=None, max_length=255)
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


def _clean_manual_lead_value(value: str | None) -> str | None:
    if value is None:
        return None
    trimmed_value = value.strip()
    return trimmed_value or None


@router.post("/leads", status_code=201)
def create_admin_lead(
    lead: ManualLeadCreate,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    """Create and assign a manually entered lead for an administrator."""
    name = _validate_lead_name(lead.name)
    if name is None:
        raise HTTPException(status_code=422, detail="Lead name is required.")

    email = _clean_manual_lead_value(lead.email)
    if email is not None and not re.fullmatch(
        r"[^@\s]+@[^@\s]+\.[^@\s]+",
        email,
        re.ASCII,
    ):
        raise HTTPException(
            status_code=422,
            detail="Please enter a valid email address.",
        )

    supplied_phone = _clean_manual_lead_value(lead.phone)
    canonical_phone = None
    if supplied_phone is not None:
        canonical_phone = canonicalize_phone(supplied_phone)
        if canonical_phone is None:
            raise HTTPException(
                status_code=422,
                detail="Please enter a valid international phone number.",
            )

    values = {
        "name": name,
        "company": _clean_manual_lead_value(lead.company),
        "email": email,
        "phone": canonical_phone,
        "canonical_phone": canonical_phone,
        "message": _clean_manual_lead_value(lead.message),
        "campaign_id": _clean_manual_lead_value(lead.campaign_id),
        "location": _clean_manual_lead_value(lead.location),
        "priority_id": lead.priority_id,
    }

    connection = engine.raw_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT market_source_id
                FROM public.market_sources
                WHERE name = %s
                """,
                (MANUAL_LEAD_SOURCE_NAME,),
            )
            source_rows = cursor.fetchall()
            if len(source_rows) != 1:
                raise HTTPException(
                    status_code=503,
                    detail="Manual lead source is missing or ambiguous.",
                )
            market_source_id = source_rows[0][0]

            if values["priority_id"] is not None:
                cursor.execute(
                    """
                    SELECT priority_id
                    FROM public.priority
                    WHERE priority_id = %s
                    """,
                    (values["priority_id"],),
                )
                if cursor.fetchone() is None:
                    raise HTTPException(
                        status_code=422,
                        detail="Invalid priority",
                    )

            if canonical_phone is not None:
                lock_canonical_phone(cursor, canonical_phone)
                match = find_lead_by_canonical_phone(
                    cursor,
                    canonical_phone,
                )
                if match.status != "not_found":
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            "Phone number already belongs to another lead "
                            "or matches unresolved legacy data."
                        ),
                    )
                cursor.execute(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM public.whatsapp_processed_messages
                        WHERE direction = 'inbound'
                          AND signature_verified IS TRUE
                          AND lead_id IS NULL
                          AND opt_out_detected IS TRUE
                          AND sender_e164 = %s
                    )
                    """,
                    (canonical_phone[1:],),
                )
                if cursor.fetchone()[0]:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            "An unlinked WhatsApp STOP event requires "
                            "review before assigning this phone identity."
                        ),
                    )

            opt_in_utc_timestamp_metadata_cursor(cursor)
            now = utc_now_naive()
            cursor.execute(
                """
                INSERT INTO public.leads
                    (company, name, email, phone, canonical_phone, source,
                     message, campaign_id, location, priority_id,
                     market_source_id, created_at, updated_at)
                VALUES
                    (%(company)s, %(name)s, %(email)s, %(phone)s,
                     %(canonical_phone)s, %(source)s, %(message)s,
                     %(campaign_id)s, %(location)s, %(priority_id)s,
                     %(market_source_id)s, %(created_at)s, %(updated_at)s)
                RETURNING lead_id
                """,
                {
                    **values,
                    "source": MANUAL_LEAD_SOURCE_NAME,
                    "market_source_id": market_source_id,
                    "created_at": now,
                    "updated_at": now,
                },
            )
            inserted = cursor.fetchone()
            if inserted is None:
                raise HTTPException(
                    status_code=500,
                    detail="Unable to create the lead.",
                )
            lead_id = int(inserted[0])
            assign_lead_and_notify(cursor, lead_id)
        connection.commit()
    except LeadAssignmentError as error:
        connection.rollback()
        raise HTTPException(
            status_code=503,
            detail="Unable to assign the new lead.",
        ) from error
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    refresh_lead_safely(lead_id)
    return {"created": True, "lead_id": lead_id}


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
    search: str | None = Query(None, max_length=200),
    market_source_id: int | None = Query(None, ge=1),
    priority_id: int | None = Query(None, ge=1),
    from_date: date | None = Query(None),
    to_date: date | None = Query(None),
    assignment_status: Literal["assigned", "unassigned"] | None = Query(None),
    salesperson_id: int | None = Query(None, ge=1),
) -> dict[str, Any]:
    """Return the latest leads for an authenticated administrator."""
    if assignment_status == "unassigned" and salesperson_id is not None:
        raise HTTPException(
            status_code=422,
            detail="A salesperson cannot be selected for unassigned leads.",
        )
    filters = build_lead_filter_conditions(
        search=search,
        market_source_id=market_source_id,
        priority_id=priority_id,
        from_date=from_date,
        to_date=to_date,
    )
    active_assignment = select(lead_assignments_table.c.id).where(
        lead_assignments_table.c.lead_id == leads_table.c.lead_id,
        lead_assignments_table.c.unassigned_at.is_(None),
    )
    if salesperson_id is not None:
        filters.append(
            active_assignment.where(
                lead_assignments_table.c.user_id == salesperson_id,
            ).exists()
        )
    elif assignment_status == "assigned":
        filters.append(active_assignment.exists())
    elif assignment_status == "unassigned":
        filters.append(~active_assignment.exists())

    count_statement = select(
        func.count(leads_table.c.lead_id),
    ).select_from(leads_table).where(*filters)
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
    lead_columns.append(leads_table.c.assigned_to_salesperson_id)
    assigned_sales_person = users_table.alias("assigned_sales_person")
    lead_statement = (
        select(
            *lead_columns,
            market_sources_table.c.name.label("source_name"),
            priority_table.c.name.label("priority_name"),
            func.nullif(
                func.trim(
                    func.concat_ws(
                        " ",
                        assigned_sales_person.c.first_name,
                        assigned_sales_person.c.last_name,
                    ),
                ),
                "",
            ).label("assigned_to_name"),
            case(
                (
                    assigned_sales_person.c.user_id.is_(None),
                    None,
                ),
                else_=assigned_sales_person.c.status == ACTIVE_STATUS,
            ).label("assigned_to_is_active"),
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
            .outerjoin(
                assigned_sales_person,
                leads_table.c.assigned_to_salesperson_id
                == assigned_sales_person.c.user_id,
            )
        )
        .where(*filters)
        .order_by(leads_table.c.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    with engine.connect() as connection:
        total_count = int(connection.execute(count_statement).scalar_one())
        rows = connection.execute(lead_statement).mappings().all()
        rows = attach_timestamp_metadata(
            connection,
            "public.leads",
            rows,
            "lead_id",
        )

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
                assigned_to_salesperson_id=row.get(
                    "assigned_to_salesperson_id",
                ),
                assigned_to_name=row.get("assigned_to_name"),
                assigned_to_is_active=row.get("assigned_to_is_active"),
                source=row["source_name"],
                priority=row["priority_name"],
                timestamp_metadata=row.get("timestamp_metadata", {}),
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
    """Return existing lead filter and form choices."""
    with engine.connect() as connection:
        sources = connection.execute(
            select(market_sources_table).order_by(
                market_sources_table.c.market_source_id,
            )
        ).mappings().all()
        priorities = connection.execute(
            select(priority_table).order_by(priority_table.c.priority_id)
        ).mappings().all()
        sales_persons = connection.execute(
            select(
                users_table.c.user_id,
                users_table.c.first_name,
                users_table.c.last_name,
            )
            .where(
                users_table.c.user_type_id == SALES_PERSON_USER_TYPE_ID,
                users_table.c.status == ACTIVE_STATUS,
            )
            .order_by(users_table.c.first_name, users_table.c.last_name)
        ).mappings().all()
    return {
        "market_sources": [dict(row) for row in sources],
        "priorities": [dict(row) for row in priorities],
        "sales_persons": [dict(row) for row in sales_persons],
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

    values["updated_at"] = utc_now_naive()
    try:
        with engine.begin() as connection:
            opt_in_utc_timestamp_metadata(connection)
            current_lead = connection.execute(
                select(leads_table.c.phone)
                .where(leads_table.c.lead_id == lead_id)
                .with_for_update()
            ).first()
            if current_lead is None:
                raise HTTPException(status_code=404, detail="Lead not found")

            if "phone" in values:
                supplied_phone = values["phone"]
                current_phone = current_lead[0]
                phone_is_unchanged = supplied_phone == current_phone or (
                    supplied_phone in (None, "")
                    and current_phone in (None, "")
                )
                if phone_is_unchanged:
                    values.pop("phone")
                elif supplied_phone is None:
                    values["canonical_phone"] = None
                else:
                    canonical_phone = canonicalize_phone(supplied_phone)
                    if canonical_phone is None:
                        raise HTTPException(
                            status_code=422,
                            detail=(
                                "Please enter a valid international phone "
                                "number."
                            ),
                        )
                    values["phone"] = canonical_phone
                    values["canonical_phone"] = canonical_phone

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
    if "market_source_id" in values:
        refresh_lead_safely(lead_id)
    return {"updated": True, "lead_id": lead_id}


@router.delete("/leads/{lead_id}")
def delete_admin_lead(
    lead_id: int,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    """Delete one CRM lead for an authenticated administrator."""
    try:
        with engine.begin() as connection:
            lead = connection.execute(
                select(leads_table.c.lead_id)
                .where(leads_table.c.lead_id == lead_id)
                .with_for_update()
            ).first()
            if lead is None:
                raise HTTPException(status_code=404, detail="Lead not found")

            references = connection.execute(
                text(
                    """
                    SELECT DISTINCT
                        child_namespace.nspname AS schema_name,
                        child_table.relname AS table_name,
                        child_column.attname AS column_name
                    FROM pg_constraint AS foreign_key
                    JOIN pg_class AS parent_table
                      ON parent_table.oid = foreign_key.confrelid
                    JOIN pg_namespace AS parent_namespace
                      ON parent_namespace.oid = parent_table.relnamespace
                    JOIN pg_class AS child_table
                      ON child_table.oid = foreign_key.conrelid
                    JOIN pg_namespace AS child_namespace
                      ON child_namespace.oid = child_table.relnamespace
                    JOIN LATERAL unnest(foreign_key.conkey)
                         WITH ORDINALITY AS child_key(attnum, ordinal)
                      ON TRUE
                    JOIN LATERAL unnest(foreign_key.confkey)
                         WITH ORDINALITY AS parent_key(attnum, ordinal)
                      ON parent_key.ordinal = child_key.ordinal
                    JOIN pg_attribute AS parent_column
                      ON parent_column.attrelid = parent_table.oid
                     AND parent_column.attnum = parent_key.attnum
                    JOIN pg_attribute AS child_column
                      ON child_column.attrelid = child_table.oid
                     AND child_column.attnum = child_key.attnum
                    WHERE foreign_key.contype = 'f'
                      AND parent_namespace.nspname = 'public'
                      AND parent_table.relname = 'leads'
                      AND parent_column.attname = 'lead_id'
                    """
                )
            ).mappings().all()
            quote = connection.dialect.identifier_preparer.quote
            for reference in references:
                child_table = (
                    f"{quote(reference['schema_name'])}."
                    f"{quote(reference['table_name'])}"
                )
                child_column = quote(reference["column_name"])
                has_related_rows = connection.execute(
                    text(
                        f"SELECT EXISTS (SELECT 1 FROM {child_table} "
                        f"WHERE {child_column} = :lead_id)"
                    ),
                    {"lead_id": lead_id},
                ).scalar_one()
                if has_related_rows:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            "Lead cannot be deleted because related records "
                            "exist. Remove or archive those records first."
                        ),
                    )

            result = connection.execute(
                delete(leads_table).where(leads_table.c.lead_id == lead_id)
            )
            if result.rowcount != 1:
                raise HTTPException(status_code=404, detail="Lead not found")
    except IntegrityError as error:
        raise HTTPException(
            status_code=409,
            detail=(
                "Lead cannot be deleted because related records exist. "
                "Remove or archive those records first."
            ),
        ) from error
    return {"deleted": True, "lead_id": lead_id}
