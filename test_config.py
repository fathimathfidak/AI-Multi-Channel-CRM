import pytest

from backend.config import (
    instagram_app_id,
    instagram_app_secret,
    whatsapp_app_secret,
    whatsapp_graph_api_version,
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
