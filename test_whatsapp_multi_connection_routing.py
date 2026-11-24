from fastapi import HTTPException
import pytest

from backend.config import whatsapp_coexistence_outbound_enabled
import backend.staff as staff


def test_coexistence_outbound_flag_defaults_to_disabled(monkeypatch):
    monkeypatch.delenv("WHATSAPP_COEXISTENCE_OUTBOUND_ENABLED", raising=False)

    assert whatsapp_coexistence_outbound_enabled() is False


def test_coexistence_outbound_is_disabled_by_default(monkeypatch):
    monkeypatch.setattr(
        staff,
        "whatsapp_embedded_signup_enabled",
        lambda: True,
    )
    monkeypatch.setattr(
        staff,
        "whatsapp_coexistence_outbound_enabled",
        lambda: False,
    )
    monkeypatch.setattr(
        staff,
        "connection_settings",
        lambda _connection_id: {"connection_type": "coexistence"},
    )

    with pytest.raises(HTTPException) as error:
        staff._require_coexistence_outbound_enabled(42)

    assert error.value.status_code == 503


def test_template_reply_uses_the_selected_connection_for_template_lookup(
    monkeypatch,
):
    template_connection_ids = []
    sender_connection_ids = []
    monkeypatch.setattr(
        staff,
        "_require_coexistence_outbound_enabled",
        lambda _connection_id: None,
    )
    monkeypatch.setattr(
        staff,
        "_whatsapp_api_settings",
        lambda **kwargs: (
            sender_connection_ids.append(kwargs.get("connection_id"))
            or ("v27.0", "synthetic-token", "phone-number-id")
        ),
    )
    monkeypatch.setattr(
        staff,
        "_manual_message_identity",
        lambda *_args, **_kwargs: {
            "phone": "+14155552671",
            "canonical_phone": "+14155552671",
            "globally_opted_out": False,
            "latest_inbound_at": "recent",
            "service_window_open": False,
        },
    )
    monkeypatch.setattr(
        staff,
        "_approved_whatsapp_templates",
        lambda connection_id=None: (
            template_connection_ids.append(connection_id)
            or [{
                "name": "approved_template",
                "language": "en_US",
                "components": [],
            }]
        ),
    )
    monkeypatch.setattr(
        staff,
        "_validated_template_components",
        lambda _template, _components: [],
    )
    monkeypatch.setattr(
        staff,
        "_begin_manual_send_attempt",
        lambda **_kwargs: ("synthetic-attempt-id", "+14155552671"),
    )
    monkeypatch.setattr(
        staff,
        "_send_manual_whatsapp_payload",
        lambda **_kwargs: {"sent": True},
    )

    result = staff.send_sales_person_lead_template(
        lead_id=101,
        reply=staff.WhatsAppTemplateReply(
            connection_id=42,
            template_name="approved_template",
            template_language="en_US",
            components=[],
        ),
        user={"user_id": 8, "user_type_id": 3},
    )

    assert result == {"sent": True}
    assert sender_connection_ids == [42]
    assert template_connection_ids == [42]
