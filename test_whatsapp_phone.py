import pytest

from backend.whatsapp_phone import (
    canonicalize_legacy_phone,
    canonicalize_phone,
    canonicalize_webhook_sender,
)
from backend.lead_phone_identity import classify_lead_phone_rows


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("+1 415 555 2671", "+14155552671"),
        ("+44 (0)20 7946 0018", "+442079460018"),
        ("+91-98765-43210", "+919876543210"),
    ],
)
def test_canonicalize_explicit_valid_international_numbers(value, expected):
    assert canonicalize_phone(value) == expected


def test_webhook_sender_accepts_valid_short_international_number():
    assert canonicalize_webhook_sender("6581234567") == "+6581234567"


def test_webhook_sender_accepts_maximum_length_e164_number():
    assert canonicalize_webhook_sender("435260181590830") == (
        "+435260181590830"
    )


@pytest.mark.parametrize(
    "value",
    [
        "14155552671",
        "4155552671",
        " +14155552671",
        "+14155552671x123",
        "+14155552671 ext 123",
        "+١٤١٥٥٥٥٢٦٧١",
        "+999123456789",
        "+1 000 000 0000",
        "+1415555267112345",
        "",
        None,
        14155552671,
    ],
)
def test_reject_invalid_ambiguous_or_noninternational_numbers(value):
    assert canonicalize_phone(value) is None


def test_webhook_sender_requires_complete_international_number():
    assert canonicalize_webhook_sender("14155552671") == "+14155552671"
    assert canonicalize_webhook_sender("+14155552671") == "+14155552671"
    assert canonicalize_webhook_sender("919876543210") == "+919876543210"
    assert canonicalize_webhook_sender("442079460018") == "+442079460018"
    assert canonicalize_webhook_sender("4155552671") is None
    assert canonicalize_webhook_sender("١٤١٥٥٥٥٢٦٧١") is None


@pytest.mark.parametrize(
    "value",
    [
        "",
        "014155552671",
        "not-a-number",
        "1415555267112345",
        "1415555267x",
        None,
        14155552671,
    ],
)
def test_webhook_sender_rejects_malformed_or_unsupported_values(value):
    assert canonicalize_webhook_sender(value) is None


@pytest.mark.parametrize(
    ("value", "region", "expected"),
    [
        ("020 7946 0018", "GB", "+442079460018"),
        ("98765 43210", "IN", "+919876543210"),
    ],
)
def test_legacy_national_number_requires_and_uses_verified_region(
    value,
    region,
    expected,
):
    assert canonicalize_legacy_phone(value, region) == expected


def test_legacy_explicit_international_number_uses_existing_validator():
    assert canonicalize_legacy_phone("+1 415 555 2671") == "+14155552671"


@pytest.mark.parametrize(
    ("value", "region"),
    [
        ("020 7946 0018", None),
        ("020 7946 0018", "ZZ"),
        ("not-a-number", "GB"),
        ("+44 20 7946 0018", "GB"),
    ],
)
def test_legacy_number_rejects_missing_or_inapplicable_region(
    value,
    region,
):
    assert canonicalize_legacy_phone(value, region) is None


def test_reviewed_canonical_identity_matches_even_when_raw_phone_is_national():
    match = classify_lead_phone_rows(
        [(42, "020 7946 0018", "+442079460018")],
        "+442079460018",
    )

    assert match.status == "matched"
    assert match.lead_id == 42


def test_unreviewed_explicit_international_phone_matches():
    match = classify_lead_phone_rows(
        [(42, "+44 (0)20 7946 0018", None)],
        "+442079460018",
    )

    assert match.status == "matched"
    assert match.lead_id == 42


def test_legacy_digits_match_webhook_sender_without_reformatting():
    match = classify_lead_phone_rows(
        [(42, "919876543210", None)],
        "+919876543210",
    )

    assert match.status == "matched"
    assert match.lead_id == 42


def test_distinct_legacy_and_canonical_candidates_remain_ambiguous():
    match = classify_lead_phone_rows(
        [
            (42, "919876543210", None),
            (43, "+919876543210", "+919876543210"),
        ],
        "+919876543210",
    )

    assert match.status == "ambiguous"
    assert match.lead_id is None
    assert match.candidate_ids == (42, 43)


def test_stored_canonical_identity_blocks_stale_display_phone_fallback():
    match = classify_lead_phone_rows(
        [(42, "+14155552671", "+442079460018")],
        "+14155552671",
    )

    assert match.status == "not_found"
    assert match.lead_id is None
