from types import SimpleNamespace

import pytest

from backend.whatsapp_provider import confirmed_provider_message_id


@pytest.mark.parametrize(
    "message_id",
    [
        "wamid.unpadded-id",
        "wamid.padded-id=",
        "wamid.double-padded-id==",
    ],
)
def test_confirmed_provider_message_id_accepts_valid_padding(message_id):
    response = SimpleNamespace(
        ok=True,
        json=lambda: {"messages": [{"id": message_id}]},
    )

    assert confirmed_provider_message_id(response) == message_id


@pytest.mark.parametrize(
    "message_id",
    [
        "",
        "=wamid.invalid",
        "wamid.invalid=padding",
        "wamid.invalid===",
        "wamid.invalid/id",
        "wamid.invalid+id",
    ],
)
def test_confirmed_provider_message_id_rejects_invalid_characters_or_padding(
    message_id,
):
    response = SimpleNamespace(
        ok=True,
        json=lambda: {"messages": [{"id": message_id}]},
    )

    assert confirmed_provider_message_id(response) is None


def test_confirmed_provider_message_id_enforces_length_limit():
    valid_id = "w" + "a" * 510 + "="
    too_long_id = "w" + "a" * 511 + "="
    valid_response = SimpleNamespace(
        ok=True,
        json=lambda: {"messages": [{"id": valid_id}]},
    )
    long_response = SimpleNamespace(
        ok=True,
        json=lambda: {"messages": [{"id": too_long_id}]},
    )

    assert len(valid_id) == 512
    assert confirmed_provider_message_id(valid_response) == valid_id
    assert confirmed_provider_message_id(long_response) is None


def test_confirmed_provider_message_id_rejects_malformed_and_error_responses():
    malformed_response = SimpleNamespace(
        ok=True,
        json=lambda: (_ for _ in ()).throw(ValueError("invalid JSON")),
    )
    error_response = SimpleNamespace(
        ok=False,
        json=lambda: {"error": {"message": "rejected"}},
    )

    assert confirmed_provider_message_id(malformed_response) is None
    assert confirmed_provider_message_id(error_response) is None
