import pytest

from backend.config import (
    instagram_app_id,
    instagram_app_secret,
    whatsapp_app_secret,
    whatsapp_coexistence_sync_enabled,
    whatsapp_customer_followup_campaign_id,
    whatsapp_followup_outbound_enabled,
    whatsapp_followup_test_delay_seconds,
    whatsapp_followup_test_lead_ids,
    whatsapp_followup_test_mode_enabled,
    whatsapp_followup_test_phone_numbers,
    whatsapp_graph_api_version,
    whatsapp_token_encryption_key,
    whatsapp_webhook_verify_token,
)


def test_instagram_app_credentials_are_required_and_separate(monkeypatch):
    monkeypatch.setenv("META_APP_ID", "shared-meta-app-id")
    monkeypatch.setenv("META_APP_SECRET", "shared-meta-app-secret")
    monkeypatch.setenv("INSTAGRAM_APP_ID", "instagram-specific-app-id")
    monkeypatch.setenv("INSTAGRAM_APP_SECRET", "instagram-specific-app-secret")

    assert instagram_app_id() == "instagram-specific-app-id"
    assert instagram_app_secret() == "instagram-specific-app-secret"

    monkeypatch.delenv("INSTAGRAM_APP_ID")
    with pytest.raises(RuntimeError, match="INSTAGRAM_APP_ID"):
        instagram_app_id()

    monkeypatch.delenv("INSTAGRAM_APP_SECRET")
    with pytest.raises(RuntimeError, match="INSTAGRAM_APP_SECRET"):
        instagram_app_secret()


def test_whatsapp_app_secret_is_required(monkeypatch):
    monkeypatch.setenv("WHATSAPP_APP_SECRET", "synthetic-whatsapp-app-secret")

    assert whatsapp_app_secret() == "synthetic-whatsapp-app-secret"

    monkeypatch.delenv("WHATSAPP_APP_SECRET")
    with pytest.raises(RuntimeError, match="WHATSAPP_APP_SECRET"):
        whatsapp_app_secret()


def test_whatsapp_verify_token_takes_precedence_over_shared_token(monkeypatch):
    monkeypatch.setenv("WHATSAPP_WEBHOOK_VERIFY_TOKEN", "whatsapp-test-token")
    monkeypatch.setenv("META_WEBHOOK_VERIFY_TOKEN", "shared-test-token")

    assert whatsapp_webhook_verify_token() == "whatsapp-test-token"


def test_whatsapp_verify_token_falls_back_to_shared_token(monkeypatch):
    monkeypatch.delenv("WHATSAPP_WEBHOOK_VERIFY_TOKEN", raising=False)
    monkeypatch.setenv("META_WEBHOOK_VERIFY_TOKEN", "shared-test-token")

    assert whatsapp_webhook_verify_token() == "shared-test-token"


@pytest.mark.parametrize("version", ["v23.0", "v25.1", "v100.12"])
def test_whatsapp_graph_api_version_accepts_version_format(
    monkeypatch,
    version,
):
    monkeypatch.setenv("WHATSAPP_GRAPH_API_VERSION", version)

    assert whatsapp_graph_api_version() == version


@pytest.mark.parametrize(
    "version",
    [None, "", "23.0", "v23", "v23.0/path", "v23.0 "],
)
def test_whatsapp_graph_api_version_rejects_missing_or_malformed_values(
    monkeypatch,
    version,
):
    if version is None:
        monkeypatch.delenv("WHATSAPP_GRAPH_API_VERSION", raising=False)
    else:
        monkeypatch.setenv("WHATSAPP_GRAPH_API_VERSION", version)

    with pytest.raises(RuntimeError, match="WHATSAPP_GRAPH_API_VERSION"):
        whatsapp_graph_api_version()


def test_followup_outbound_and_test_mode_are_disabled_by_default(monkeypatch):
    monkeypatch.delenv(
        "WHATSAPP_FOLLOWUP_OUTBOUND_SENDING_ENABLED",
        raising=False,
    )
    monkeypatch.delenv(
        "WHATSAPP_FOLLOWUP_TEST_MODE_ENABLED",
        raising=False,
    )

    assert not whatsapp_followup_outbound_enabled()
    assert not whatsapp_followup_test_mode_enabled()


def test_whatsapp_coexistence_sync_is_separately_disabled_by_default(
    monkeypatch,
):
    monkeypatch.delenv("WHATSAPP_COEXISTENCE_SYNC_ENABLED", raising=False)
    monkeypatch.setenv("WHATSAPP_EMBEDDED_SIGNUP_ENABLED", "true")

    assert whatsapp_coexistence_sync_enabled() is False

    monkeypatch.setenv("WHATSAPP_COEXISTENCE_SYNC_ENABLED", "true")
    assert whatsapp_coexistence_sync_enabled() is True


@pytest.mark.parametrize("value", ["", "yes", "1"])
def test_whatsapp_coexistence_sync_flag_rejects_invalid_values(
    monkeypatch,
    value,
):
    monkeypatch.setenv("WHATSAPP_COEXISTENCE_SYNC_ENABLED", value)

    with pytest.raises(
        RuntimeError,
        match="WHATSAPP_COEXISTENCE_SYNC_ENABLED",
    ):
        whatsapp_coexistence_sync_enabled()


def test_test_mode_settings_validate_allowlists_and_short_delay(monkeypatch):
    monkeypatch.setenv(
        "WHATSAPP_FOLLOWUP_TEST_LEAD_IDS",
        "12, 34",
    )
    monkeypatch.setenv(
        "WHATSAPP_FOLLOWUP_TEST_PHONE_NUMBERS",
        "+14155550123",
    )
    monkeypatch.setenv("WHATSAPP_FOLLOWUP_TEST_DELAY_SECONDS", "90")

    assert whatsapp_followup_test_lead_ids() == frozenset({12, 34})
    assert whatsapp_followup_test_phone_numbers() == frozenset({
        "+14155550123",
    })
    assert whatsapp_followup_test_delay_seconds() == 90


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("WHATSAPP_FOLLOWUP_TEST_LEAD_IDS", "0"),
        ("WHATSAPP_FOLLOWUP_TEST_LEAD_IDS", "one"),
        ("WHATSAPP_FOLLOWUP_TEST_PHONE_NUMBERS", "4155550123"),
        ("WHATSAPP_FOLLOWUP_TEST_DELAY_SECONDS", "5"),
        ("WHATSAPP_FOLLOWUP_TEST_DELAY_SECONDS", "3601"),
    ],
)
def test_test_mode_rejects_invalid_safety_settings(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError):
        if name == "WHATSAPP_FOLLOWUP_TEST_LEAD_IDS":
            whatsapp_followup_test_lead_ids()
        elif name == "WHATSAPP_FOLLOWUP_TEST_PHONE_NUMBERS":
            whatsapp_followup_test_phone_numbers()
        else:
            whatsapp_followup_test_delay_seconds()


def test_followup_campaign_id_is_optional_but_must_be_positive(monkeypatch):
    monkeypatch.delenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_CAMPAIGN_ID",
        raising=False,
    )
    assert whatsapp_customer_followup_campaign_id() is None

    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_CAMPAIGN_ID", "77")
    assert whatsapp_customer_followup_campaign_id() == 77

    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_CAMPAIGN_ID", "0")
    with pytest.raises(RuntimeError, match="WHATSAPP_CUSTOMER_FOLLOWUP_CAMPAIGN_ID"):
        whatsapp_customer_followup_campaign_id()


def test_whatsapp_token_encryption_key_is_required(monkeypatch):
    monkeypatch.setenv(
        "WHATSAPP_TOKEN_ENCRYPTION_KEY",
        "synthetic-fernet-key",
    )

    assert whatsapp_token_encryption_key() == "synthetic-fernet-key"

    monkeypatch.delenv("WHATSAPP_TOKEN_ENCRYPTION_KEY")
    with pytest.raises(RuntimeError, match="WHATSAPP_TOKEN_ENCRYPTION_KEY"):
        whatsapp_token_encryption_key()
