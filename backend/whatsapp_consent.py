"""Backend support for auditable WhatsApp customer follow-up consent."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import re
import secrets
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from backend.auth import (
    ADMIN_USER_TYPE_ID,
    SALES_PERSON_USER_TYPE_ID,
    admin_user,
    current_user,
)
from backend.config import frontend_base_url, whatsapp_customer_followup_enabled
from backend.database import engine
from backend.whatsapp_phone import canonicalize_phone


router = APIRouter(prefix="/whatsapp-consent", tags=["whatsapp-consent"])


class CreateCampaignRequest(BaseModel):
    campaign_key: str = Field(min_length=1, max_length=100)
    purpose: str = Field(min_length=1, max_length=500)
    business_display_name: str = Field(min_length=1, max_length=200)
    consent_text_version: str = Field(min_length=1, max_length=50)
    consent_text: str = Field(min_length=1, max_length=4096)
    message_types: str = Field(min_length=1, max_length=1000)
    frequency_description: str = Field(min_length=1, max_length=1000)
    withdrawal_instructions: str = Field(min_length=1, max_length=1000)

    @field_validator(
        "campaign_key",
        "purpose",
        "business_display_name",
        "consent_text_version",
        "consent_text",
        "message_types",
        "frequency_description",
        "withdrawal_instructions",
        mode="before",
    )
    @classmethod
    def reject_blank_campaign_disclosures(cls, value: Any) -> Any:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Campaign disclosures cannot be blank")
        return value.strip()


class CampaignApprovalRequest(BaseModel):
    approval_reference: str = Field(min_length=1, max_length=512)


class CampaignIdentityReviewRequest(BaseModel):
    evidence_reference: str = Field(min_length=1, max_length=512)


class CampaignMaterialsReviewRequest(BaseModel):
    evidence_reference: str = Field(min_length=1, max_length=512)


class ConsentRequestCreate(BaseModel):
    lead_id: int = Field(gt=0)


class CustomerConsentPreviewRequest(BaseModel):
    token: str = Field(min_length=32, max_length=128, pattern="^[A-Za-z0-9_-]+$")


class CustomerConsentDecisionRequest(CustomerConsentPreviewRequest):
    decision: str = Field(pattern="^(accepted|declined)$")
    phone_number: str = Field(min_length=7, max_length=32)


class StaffEvidenceRequest(BaseModel):
    evidence_type: str = Field(pattern="^(written_opt_in|staff_revocation)$")
    lead_id: int = Field(gt=0)
    campaign_id: int = Field(gt=0)
    phone_e164: str = Field(pattern="^[1-9][0-9]{1,14}$")
    document_reference: str | None = Field(default=None, max_length=512)
    document_hash: str | None = Field(
        default=None,
        pattern="^[0-9a-f]{64}$",
    )
    action_reference: str | None = Field(default=None, max_length=512)

    @model_validator(mode="after")
    def validate_evidence_fields(self) -> "StaffEvidenceRequest":
        if self.evidence_type == "written_opt_in":
            reference = self.document_reference
            if (
                reference is None
                or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,511}", reference)
                is None
                or ".." in reference
                or "://" in reference
                or self.document_hash is None
                or self.action_reference is not None
            ):
                raise ValueError(
                    "Written opt-in requires an application document key "
                    "and SHA-256 hash"
                )
        elif (
            self.action_reference is None
            or not self.action_reference.strip()
            or self.document_reference is not None
            or self.document_hash is not None
        ):
            raise ValueError(
                "Staff revocation requires an action reference only"
            )
        return self


@dataclass(frozen=True)
class ConsentPermission:
    allowed: bool
    reason: str


def canonical_whatsapp_number(value: Any) -> str | None:
    """Return the digits of a validated explicit-international E.164 value."""
    canonical_phone = canonicalize_phone(value)
    return canonical_phone[1:] if canonical_phone is not None else None


def consent_text_hash(consent_text_version: str, consent_text: str) -> str:
    canonical = f"{consent_text_version}\n{consent_text}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _authorize_lead_access(
    connection: Any,
    lead_id: int,
    user: dict[str, Any],
) -> None:
    if user["user_type_id"] == ADMIN_USER_TYPE_ID:
        return
    if user["user_type_id"] != SALES_PERSON_USER_TYPE_ID:
        raise HTTPException(status_code=403, detail="Consent access denied")

    assigned = connection.execute(
        text(
            """
            SELECT EXISTS (
                SELECT 1
                FROM public.lead_assignments
                WHERE lead_id = :lead_id
                  AND user_id = :user_id
                  AND unassigned_at IS NULL
            )
            """
        ),
        {"lead_id": lead_id, "user_id": user["user_id"]},
    ).scalar_one()
    if not assigned:
        raise HTTPException(status_code=404, detail="Lead not found")


def _customer_no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"


def _customer_no_store_error(status_code: int, detail: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail=detail,
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )


def check_customer_followup_permission(
    connection: Any,
    lead_id: int,
    campaign_id: int,
) -> ConsentPermission:
    """Return a fail-closed decision for a customer/campaign permission pair."""
    if not whatsapp_customer_followup_enabled():
        return ConsentPermission(False, "whatsapp_followups_disabled")

    row = connection.execute(
        text(
            """
            SELECT
                campaign.status AS campaign_status,
                campaign.starts_at,
                campaign.ends_at,
                lead.canonical_phone AS canonical_phone,
                campaign_event.event_type,
                campaign_event.source_type,
                campaign_event.event_at,
                campaign_event.phone_e164,
                campaign_event.consent_text_hash,
                campaign_event.consent_text_version,
                global_opt_out.recorded_at AS global_opt_out_at
            FROM public.whatsapp_consent_campaigns AS campaign
            JOIN public.leads AS lead
              ON lead.lead_id = :lead_id
            LEFT JOIN LATERAL (
                SELECT event.event_type,
                       event.source_type,
                       event.event_at,
                       event.phone_e164,
                       event.consent_text_hash,
                       event.consent_text_version
                FROM public.whatsapp_consent_events AS event
                WHERE event.lead_id = :lead_id
                  AND event.campaign_id = :campaign_id
                  AND event.phone_e164 = regexp_replace(
                      lead.canonical_phone, '^\\+', ''
                  )
                ORDER BY event.event_at DESC, event.event_id DESC
                LIMIT 1
            ) AS campaign_event ON TRUE
            LEFT JOIN LATERAL (
                SELECT opt_out.recorded_at
                FROM public.whatsapp_consent_global_opt_outs AS opt_out
                WHERE opt_out.lead_id = :lead_id
                  AND opt_out.phone_e164 = regexp_replace(
                      lead.canonical_phone, '^\\+', ''
                  )
                ORDER BY opt_out.recorded_at DESC, opt_out.opt_out_id DESC
                LIMIT 1
            ) AS global_opt_out ON TRUE
            WHERE campaign.campaign_id = :campaign_id
            """
        ),
        {"lead_id": lead_id, "campaign_id": campaign_id},
    ).mappings().first()

    if row is None:
        return ConsentPermission(False, "campaign_or_lead_not_found")

    phone = canonical_whatsapp_number(row["canonical_phone"])
    if phone is None:
        return ConsentPermission(False, "invalid_whatsapp_phone")
    if row["campaign_status"] != "active":
        return ConsentPermission(False, "campaign_not_active")
    if row["starts_at"] is not None and row["starts_at"] > datetime.now(timezone.utc):
        return ConsentPermission(False, "campaign_not_started")
    if row["ends_at"] is not None and row["ends_at"] <= datetime.now(timezone.utc):
        return ConsentPermission(False, "campaign_closed")
    if row["event_type"] != "granted":
        return ConsentPermission(False, "permission_not_granted")
    if row["source_type"] != "customer_consent_form":
        return ConsentPermission(False, "customer_consent_not_verified")
    if (
        row["global_opt_out_at"] is not None
        and row["global_opt_out_at"] > row["event_at"]
    ):
        return ConsentPermission(False, "customer_opted_out_globally")
    if row["phone_e164"] != phone:
        return ConsentPermission(False, "phone_mismatch")
    if not row["consent_text_hash"] or not row["consent_text_version"]:
        return ConsentPermission(False, "consent_evidence_incomplete")
    return ConsentPermission(True, "consented")


def _lookup_active_campaign(
    connection: Any,
    campaign_key: str,
) -> dict[str, Any] | None:
    return connection.execute(
        text(
            """
            SELECT campaign_id, status
            FROM public.whatsapp_consent_campaigns
            WHERE campaign_key = :campaign_key
            """
        ),
        {"campaign_key": campaign_key.strip()},
    ).mappings().first()


@router.get("/campaigns")
def list_consent_campaigns(
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    """List consent campaigns for authenticated administrators."""
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                """
                SELECT campaign_id, campaign_key, purpose,
                       business_display_name, status, message_types,
                       frequency_description, withdrawal_instructions,
                       business_identity_reviewed_at,
                       required_materials_reviewed_at,
                       campaign_approved_at, created_at, updated_at
                FROM public.whatsapp_consent_campaigns
                ORDER BY created_at DESC, campaign_id DESC
                """
            )
        ).mappings().all()
    return {"campaigns": [dict(row) for row in rows], "total": len(rows)}


@router.post("/campaigns", status_code=201)
def create_consent_campaign(
    request: CreateCampaignRequest,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    """Create a draft campaign. No campaign is active or permission-granting."""
    campaign_key = request.campaign_key.strip()
    with engine.begin() as connection:
        existing = _lookup_active_campaign(connection, campaign_key)
        if existing is not None:
            raise HTTPException(status_code=409, detail="Campaign key already exists")
        try:
            campaign_id = connection.execute(
                text(
                    """
                    SELECT public.create_whatsapp_consent_campaign(
                        :campaign_key,
                        :purpose,
                        :business_display_name,
                        :consent_text,
                        :consent_text_version,
                        :created_by
                    )
                    """
                ),
                {
                    "campaign_key": campaign_key,
                    "purpose": request.purpose.strip(),
                    "business_display_name": request.business_display_name.strip(),
                    "consent_text": request.consent_text,
                    "consent_text_version": request.consent_text_version.strip(),
                    "created_by": user["user_id"],
                },
            ).scalar_one()
            connection.execute(
                text(
                    """
                    SELECT public.set_whatsapp_consent_campaign_message_details(
                        :campaign_id,
                        :message_types,
                        :frequency_description,
                        :withdrawal_instructions,
                        :actor_user_id
                    )
                    """
                ),
                {
                    "campaign_id": campaign_id,
                    "message_types": request.message_types.strip(),
                    "frequency_description": request.frequency_description.strip(),
                    "withdrawal_instructions": request.withdrawal_instructions.strip(),
                    "actor_user_id": user["user_id"],
                },
            )
        except IntegrityError as error:
            raise HTTPException(
                status_code=409,
                detail="Campaign key already exists",
            ) from error
    if campaign_id is None:
        raise HTTPException(status_code=500, detail="Campaign could not be created")
    return {
        "campaign_id": int(campaign_id),
        "campaign_key": campaign_key,
        "status": "draft",
        "consent_text_hash": consent_text_hash(
            request.consent_text_version.strip(),
            request.consent_text,
        ),
        "message_details_saved": True,
    }


@router.post("/campaigns/{campaign_id}/identity-review")
def record_campaign_identity_review(
    campaign_id: int,
    request: CampaignIdentityReviewRequest,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    evidence_reference = request.evidence_reference.strip()
    if (
        re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,511}", evidence_reference)
        is None
        or ".." in evidence_reference
        or "://" in evidence_reference
    ):
        raise HTTPException(
            status_code=422,
            detail="Evidence reference must be an application evidence key",
        )

    with engine.begin() as connection:
        connection.execute(
            text(
                """
                SELECT public.record_whatsapp_campaign_identity_review(
                    :campaign_id,
                    :evidence_reference,
                    :actor_user_id
                )
                """
            ),
            {
                "campaign_id": campaign_id,
                "evidence_reference": evidence_reference,
                "actor_user_id": user["user_id"],
            },
        )
    return {
        "campaign_id": campaign_id,
        "identity_review_recorded": True,
        "identity_independently_verified": False,
    }


@router.post("/campaigns/{campaign_id}/required-materials-review")
def record_campaign_materials_review(
    campaign_id: int,
    request: CampaignMaterialsReviewRequest,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    evidence_reference = request.evidence_reference.strip()
    if (
        re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,511}", evidence_reference)
        is None
        or ".." in evidence_reference
        or "://" in evidence_reference
    ):
        raise HTTPException(
            status_code=422,
            detail="Evidence reference must be an application evidence key",
        )

    with engine.begin() as connection:
        connection.execute(
            text(
                """
                SELECT public.record_whatsapp_campaign_materials_review(
                    :campaign_id,
                    :evidence_reference,
                    :actor_user_id
                )
                """
            ),
            {
                "campaign_id": campaign_id,
                "evidence_reference": evidence_reference,
                "actor_user_id": user["user_id"],
            },
        )
    return {
        "campaign_id": campaign_id,
        "required_materials_review_recorded": True,
        "legal_approval_claimed": False,
    }


@router.post("/campaigns/{campaign_id}/approve")
def approve_consent_campaign(
    campaign_id: int,
    request: CampaignApprovalRequest,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    approval_reference = request.approval_reference.strip()
    if (
        re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,511}",
            approval_reference,
        )
        is None
        or ".." in approval_reference
        or "://" in approval_reference
    ):
        raise HTTPException(
            status_code=422,
            detail="Approval reference must be an application evidence key",
        )

    with engine.begin() as connection:
        try:
            result = connection.execute(
                text(
                    """
                    SELECT public.approve_whatsapp_consent_campaign(
                        :campaign_id,
                        :actor_user_id,
                        :approval_reference
                    )
                    """
                ),
                {
                    "campaign_id": campaign_id,
                    "actor_user_id": user["user_id"],
                    "approval_reference": approval_reference,
                },
            ).scalar_one()
        except IntegrityError as error:
            raise HTTPException(
                status_code=409,
                detail="Campaign approval could not be recorded",
            ) from error
    return {"campaign_id": campaign_id, "approval_result": result}


@router.get("/leads/{lead_id}/eligible-campaigns")
def eligible_consent_campaigns(
    lead_id: int,
    user: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    with engine.connect() as connection:
        _authorize_lead_access(connection, lead_id, user)
        rows = connection.execute(
            text(
                """
                SELECT campaign_id, campaign_key, purpose,
                       business_display_name, message_types,
                       frequency_description, withdrawal_instructions,
                       consent_text, consent_text_version
                FROM public.whatsapp_consent_campaigns
                WHERE status = 'approved'
                  AND message_types IS NOT NULL
                  AND frequency_description IS NOT NULL
                  AND withdrawal_instructions IS NOT NULL
                  AND business_identity_review_reference IS NOT NULL
                  AND business_identity_reviewed_at IS NOT NULL
                  AND business_identity_reviewed_by IS NOT NULL
                  AND required_materials_review_reference IS NOT NULL
                  AND required_materials_reviewed_at IS NOT NULL
                  AND required_materials_reviewed_by IS NOT NULL
                ORDER BY campaign_id
                """
            )
        ).mappings().all()
    return {
        "campaigns": [
            {
                "campaign_id": int(row["campaign_id"]),
                "campaign_key": row["campaign_key"],
                "purpose": row["purpose"],
            }
            for row in rows
        ]
    }


@router.post("/campaigns/{campaign_id}/requests", status_code=201)
def create_customer_consent_request(
    campaign_id: int,
    request: ConsentRequestCreate,
    user: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    token = secrets.token_urlsafe(32)
    token_digest = _token_digest(token)
    external_request_id = uuid4()

    with engine.begin() as connection:
        _authorize_lead_access(connection, request.lead_id, user)
        database_now = connection.execute(
            text("SELECT clock_timestamp()")
        ).scalar_one()
        expires_at = database_now + timedelta(hours=24)
        lead = connection.execute(
            text(
                "SELECT canonical_phone FROM public.leads "
                "WHERE lead_id = :lead_id"
            ),
            {"lead_id": request.lead_id},
        ).mappings().first()
        if lead is None:
            raise HTTPException(status_code=404, detail="Lead not found")
        phone_e164 = canonical_whatsapp_number(lead["canonical_phone"])
        if phone_e164 is None:
            raise HTTPException(
                status_code=422,
                detail="Lead does not have a valid WhatsApp phone number",
            )
        try:
            connection.execute(
                text(
                    """
                    SELECT public.create_whatsapp_consent_request(
                        :external_request_id,
                        :lead_id,
                        :campaign_id,
                        :phone_e164,
                        :token_digest,
                        :expires_at,
                        :actor_user_id
                    )
                    """
                ),
                {
                    "external_request_id": external_request_id,
                    "lead_id": request.lead_id,
                    "campaign_id": campaign_id,
                    "phone_e164": phone_e164,
                    "token_digest": token_digest,
                    "expires_at": expires_at,
                    "actor_user_id": user["user_id"],
                },
            )
        except IntegrityError as error:
            raise HTTPException(
                status_code=409,
                detail="Consent request could not be created",
            ) from error

    return {
        "request_reference": str(external_request_id),
        "consent_url": (
            f"{frontend_base_url()}/whatsapp-consent#token={token}"
        ),
        "expires_at": expires_at.isoformat(),
        "delivery": "manual_only",
    }


@router.post("/customer/preview")
def preview_customer_consent(
    request: CustomerConsentPreviewRequest,
    response: Response,
) -> dict[str, Any]:
    _customer_no_store(response)
    digest = _token_digest(request.token)
    with engine.connect() as connection:
        row = connection.execute(
            text(
                """
                SELECT request.status, request.expires_at,
                       request.phone_e164, campaign.purpose,
                       campaign.business_display_name,
                       campaign.message_types,
                       campaign.frequency_description,
                       campaign.withdrawal_instructions,
                       campaign.consent_text,
                       campaign.consent_text_version,
                       decision.decision
                FROM public.whatsapp_consent_requests AS request
                JOIN public.whatsapp_consent_campaigns AS campaign
                  ON campaign.campaign_id = request.campaign_id
                LEFT JOIN public.whatsapp_consent_customer_decisions AS decision
                  ON decision.request_id = request.request_id
                WHERE request.token_digest = :token_digest
                """
            ),
            {"token_digest": digest},
        ).mappings().first()
    if row is None:
        raise _customer_no_store_error(404, "Consent link is invalid")
    if row["decision"] is not None or row["status"] != "issued":
        raise _customer_no_store_error(
            409,
            "Consent link has already been used",
        )
    if row["expires_at"] <= datetime.now(timezone.utc):
        raise _customer_no_store_error(410, "Consent link has expired")
    if any(
        row[field] is None
        for field in (
            "message_types",
            "frequency_description",
            "withdrawal_instructions",
        )
    ):
        raise _customer_no_store_error(
            409,
            "Campaign details are unavailable",
        )

    phone = row["phone_e164"]
    return {
        "business_display_name": row["business_display_name"],
        "purpose": row["purpose"],
        "message_types": row["message_types"],
        "frequency_description": row["frequency_description"],
        "withdrawal_instructions": row["withdrawal_instructions"],
        "consent_text": row["consent_text"],
        "consent_text_version": row["consent_text_version"],
        "phone_confirmation_hint": f"ending in {phone[-4:]}",
    }


@router.post("/customer/decision")
def record_customer_consent_decision(
    request: CustomerConsentDecisionRequest,
    response: Response,
) -> dict[str, str]:
    _customer_no_store(response)
    digest = _token_digest(request.token)
    supplied_phone = canonical_whatsapp_number(request.phone_number)
    if supplied_phone is None:
        raise _customer_no_store_error(422, "Phone number is invalid")

    with engine.begin() as connection:
        row = connection.execute(
            text(
                """
                SELECT phone_e164
                FROM public.whatsapp_consent_requests
                WHERE token_digest = :token_digest
                FOR UPDATE
                """
            ),
            {"token_digest": digest},
        ).mappings().first()
        if row is None:
            raise _customer_no_store_error(404, "Consent link is invalid")
        if row["phone_e164"] != supplied_phone:
            raise _customer_no_store_error(
                422,
                "Phone number does not match this consent request",
            )
        result = connection.execute(
            text(
                """
                SELECT public.decide_whatsapp_consent_request(
                    :token_digest,
                    :decision
                )
                """
            ),
            {"token_digest": digest, "decision": request.decision},
        ).scalar_one()

    if result in {"expired"}:
        raise _customer_no_store_error(410, "Consent link has expired")
    if result in {"invalid_request"}:
        raise _customer_no_store_error(404, "Consent link is invalid")
    if result == "campaign_unavailable":
        raise _customer_no_store_error(
            409,
            "Campaign is no longer available",
        )
    if result not in {
        "accepted",
        "declined",
        "already_accepted",
        "already_declined",
    }:
        raise _customer_no_store_error(
            409,
            "Consent decision could not be recorded",
        )
    return {"decision": result}


@router.post("/staff-evidence", status_code=201)
def create_staff_consent_evidence(
    request: StaffEvidenceRequest,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    evidence_id = uuid4()
    with engine.begin() as connection:
        try:
            connection.execute(
                text(
                    """
                    SELECT public.create_whatsapp_consent_staff_evidence(
                        :evidence_id,
                        :evidence_type,
                        :lead_id,
                        :campaign_id,
                        :phone_e164,
                        :actor_user_id,
                        :document_reference,
                        :document_hash,
                        :action_reference
                    )
                    """
                ),
                {
                    "evidence_id": evidence_id,
                    "evidence_type": request.evidence_type,
                    "lead_id": request.lead_id,
                    "campaign_id": request.campaign_id,
                    "phone_e164": request.phone_e164,
                    "actor_user_id": user["user_id"],
                    "document_reference": request.document_reference,
                    "document_hash": request.document_hash,
                    "action_reference": request.action_reference,
                },
            )
        except IntegrityError as error:
            raise HTTPException(
                status_code=409,
                detail="Staff consent evidence could not be recorded",
            ) from error
    return {
        "evidence_id": str(evidence_id),
        "recorded": True,
        "document_authenticity_verified": False,
    }


@router.get("/campaigns/{campaign_key}/status/{lead_id}")
def consent_status(
    campaign_key: str,
    lead_id: int,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    """Return a safe, staff-only permission decision for diagnostics."""
    with engine.connect() as connection:
        campaign = _lookup_active_campaign(connection, campaign_key)
        if campaign is None:
            raise HTTPException(status_code=404, detail="Campaign not found")
        permission = check_customer_followup_permission(
            connection,
            lead_id,
            int(campaign["campaign_id"]),
        )
    return {
        "campaign_key": campaign_key,
        "lead_id": lead_id,
        "allowed": permission.allowed,
        "reason": permission.reason,
    }
