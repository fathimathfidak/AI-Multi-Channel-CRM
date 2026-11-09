"""Shared lead lookup and serialization for canonical phone identities."""

from dataclasses import dataclass
from typing import Any

from backend.whatsapp_phone import (
    canonicalize_phone,
    legacy_digits_candidate,
)


@dataclass(frozen=True)
class LeadPhoneMatch:
    status: str
    lead_id: int | None
    candidate_ids: tuple[int, ...]


def lock_canonical_phone(cursor: Any, canonical_phone: str) -> None:
    cursor.execute(
        """
        SELECT pg_advisory_xact_lock(
            hashtextextended(%(canonical_phone)s, 0)
        )
        """,
        {"canonical_phone": canonical_phone},
    )


def find_lead_by_canonical_phone(
    cursor: Any,
    canonical_phone: str,
    *,
    exclude_lead_id: int | None = None,
) -> LeadPhoneMatch:
    """Resolve only a single proven canonical match; legacy guesses block."""
    cursor.execute(
        """
        SELECT lead_id, phone, canonical_phone
        FROM public.leads
        """
    )
    return classify_lead_phone_rows(
        cursor.fetchall(),
        canonical_phone,
        exclude_lead_id=exclude_lead_id,
    )


def classify_lead_phone_rows(
    rows: Any,
    canonical_phone: str,
    *,
    exclude_lead_id: int | None = None,
) -> LeadPhoneMatch:
    matching_ids: list[int] = []
    ambiguous_ids: list[int] = []
    for row in rows:
        lead_id, display_phone, stored_canonical = row
        lead_id = int(lead_id)
        if lead_id == exclude_lead_id:
            continue
        if stored_canonical == canonical_phone:
            matching_ids.append(lead_id)
            continue
        normalized_display = canonicalize_phone(display_phone)
        if normalized_display == canonical_phone:
            ambiguous_ids.append(lead_id)
        elif legacy_digits_candidate(display_phone, canonical_phone):
            ambiguous_ids.append(lead_id)

    candidate_ids = tuple(sorted(set(matching_ids + ambiguous_ids)))
    if ambiguous_ids or len(matching_ids) > 1:
        return LeadPhoneMatch("ambiguous", None, candidate_ids)
    if matching_ids:
        return LeadPhoneMatch("matched", matching_ids[0], candidate_ids)
    return LeadPhoneMatch("not_found", None, ())
