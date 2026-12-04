"""Role-scoped capture endpoint for structured lead-scoring inputs."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from backend.auth import admin_user, sales_person_user
from backend.database import engine
from backend.lead_details import _require_salesperson_ownership
from backend.lead_scoring.v1.service import refresh_lead_safely


router = APIRouter(tags=["lead-scoring"])
ProductInterest = Literal[
    "SUV",
    "Sedan",
    "Hatchback",
    "Electric Vehicle",
    "Motorcycle",
    "Other",
]
EnquiryType = Literal[
    "product_information",
    "price_quote",
    "discount_offer",
    "test_drive",
    "financing",
    "availability",
]


class LeadScoringInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_interest: ProductInterest | None = None
    enquiry_type: EnquiryType | None = None
    price_enquiry: bool | None = None
    discount_enquiry: bool | None = None
    test_drive_interest: bool | None = None


def _save_inputs(
    lead_id: int,
    changes: LeadScoringInput,
    salesperson_id: int | None,
) -> dict[str, Any]:
    values = changes.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(422, "At least one scoring input is required")
    assignments = ", ".join(
        f"{column} = EXCLUDED.{column}" for column in values
    )
    columns = ", ".join(values)
    placeholders = ", ".join(f":{column}" for column in values)
    statement = text(
        f"""
        INSERT INTO public.lead_scoring_inputs (lead_id, {columns})
        SELECT :lead_id, {placeholders}
        WHERE EXISTS (
            SELECT 1 FROM public.leads WHERE lead_id = :lead_id
        )
        ON CONFLICT (lead_id) DO UPDATE
        SET {assignments}, updated_at = clock_timestamp()
        RETURNING lead_id
        """
    )
    with engine.begin() as connection:
        if salesperson_id is not None:
            _require_salesperson_ownership(
                connection,
                lead_id,
                salesperson_id,
            )
        result = connection.execute(
            statement,
            {"lead_id": lead_id, **values},
        ).first()
        if result is None:
            raise HTTPException(404, "Lead not found")
    refresh_lead_safely(lead_id)
    return {"lead_id": lead_id, "saved": True}


@router.put("/admin/leads/{lead_id}/scoring-inputs")
def save_admin_lead_scoring_inputs(
    lead_id: int,
    changes: LeadScoringInput,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    return _save_inputs(lead_id, changes, None)


@router.put("/staff/sales-person/leads/{lead_id}/scoring-inputs")
def save_salesperson_lead_scoring_inputs(
    lead_id: int,
    changes: LeadScoringInput,
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, Any]:
    return _save_inputs(lead_id, changes, int(user["user_id"]))
