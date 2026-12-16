"""Backend configuration loaded from environment variables."""

import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import URL


load_dotenv()

_LAN_FRONTEND_ORIGIN = "http://192.168.7.79:3000"


def database_url() -> str:
    """Build the SQLAlchemy PostgreSQL URL for the existing test database."""
    explicit_url = os.getenv("DATABASE_URL")
    if explicit_url:
        return explicit_url

    user = os.getenv("META_TEST_DB_USER", "postgres")
    password = os.getenv("META_TEST_DB_PASSWORD", "")
    host = os.getenv("META_TEST_DB_HOST", "127.0.0.1")
    port = os.getenv("META_TEST_DB_PORT", "5432")
    name = os.getenv("META_TEST_DB_NAME", "meta_lead_test_db")
    return URL.create(
        "postgresql+psycopg",
        username=user,
        password=password,
        host=host,
        port=int(port),
        database=name,
    ).render_as_string(hide_password=False)


def call_recordings_storage_dir() -> Path:
    """Return a private, non-static directory for uploaded call audio."""
    configured = os.getenv("CALL_RECORDINGS_STORAGE_DIR")
    if configured and configured.strip():
        return Path(configured).expanduser().resolve()
    return (
        Path(__file__).resolve().parents[1]
        / "backend_data"
        / "call_recordings"
    )


def call_recordings_max_size_bytes() -> int:
    """Return the maximum accepted recording size (default 100 MiB)."""
    raw_value = os.getenv("CALL_RECORDINGS_MAX_SIZE_BYTES", str(100 * 1024 * 1024))
    try:
        value = int(raw_value)
    except ValueError as error:
        raise RuntimeError(
            "CALL_RECORDINGS_MAX_SIZE_BYTES must be a positive integer"
        ) from error
    if value <= 0 or value > 1024 * 1024 * 1024:
        raise RuntimeError(
            "CALL_RECORDINGS_MAX_SIZE_BYTES must be between 1 byte and 1 GiB"
        )
    return value


def cors_origins() -> list[str]:
    """Return configured browser origins for the frontend."""
    value = os.getenv(
        "BACKEND_CORS_ORIGINS",
        "http://localhost:3000,http://localhost:3001",
    )
    origins = [origin.strip() for origin in value.split(",") if origin.strip()]
    if _LAN_FRONTEND_ORIGIN not in origins:
        origins.append(_LAN_FRONTEND_ORIGIN)
    return origins


def cors_origin_regex() -> str:
    """Allow Flutter web development servers on loopback with any port."""
    return r"^http://(?:localhost|127\.0\.0\.1):[0-9]+$"


def whatsapp_initial_auto_reply_enabled() -> bool:
    """Return whether the initial WhatsApp automatic reply is explicitly enabled."""
    value = os.getenv("WHATSAPP_INITIAL_AUTO_REPLY_ENABLED", "false")
    normalized = value.strip().lower()
    if normalized not in {"true", "false"}:
        raise RuntimeError(
            "WHATSAPP_INITIAL_AUTO_REPLY_ENABLED must be true or false"
        )
    return normalized == "true"


def whatsapp_customer_followup_enabled() -> bool:
    """Return whether follow-up consent diagnostics are enabled."""
    value = os.getenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "false")
    normalized = value.strip().lower()
    if normalized not in {"true", "false"}:
        raise RuntimeError(
            "WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED must be true or false"
        )
    return normalized == "true"


def whatsapp_followup_outbound_enabled() -> bool:
    return _boolean_setting(
        "WHATSAPP_FOLLOWUP_OUTBOUND_SENDING_ENABLED",
        default=False,
    )


def whatsapp_followup_test_mode_enabled() -> bool:
    return _boolean_setting(
        "WHATSAPP_FOLLOWUP_TEST_MODE_ENABLED",
        default=False,
    )


def whatsapp_followup_test_lead_ids() -> frozenset[int]:
    values = _comma_separated_setting("WHATSAPP_FOLLOWUP_TEST_LEAD_IDS")
    try:
        lead_ids = frozenset(int(value) for value in values)
    except ValueError as error:
        raise RuntimeError(
            "WHATSAPP_FOLLOWUP_TEST_LEAD_IDS must contain positive integers"
        ) from error
    if any(lead_id <= 0 for lead_id in lead_ids):
        raise RuntimeError(
            "WHATSAPP_FOLLOWUP_TEST_LEAD_IDS must contain positive integers"
        )
    return lead_ids


def whatsapp_followup_test_phone_numbers() -> frozenset[str]:
    values = _comma_separated_setting(
        "WHATSAPP_FOLLOWUP_TEST_PHONE_NUMBERS"
    )
    from backend.whatsapp_phone import canonicalize_phone

    numbers: set[str] = set()
    for value in values:
        number = canonicalize_phone(value)
        if number is None or number != value:
            raise RuntimeError(
                "WHATSAPP_FOLLOWUP_TEST_PHONE_NUMBERS must contain E.164 numbers"
            )
        numbers.add(number)
    return frozenset(numbers)


def whatsapp_followup_test_delay_seconds() -> int:
    value = os.getenv("WHATSAPP_FOLLOWUP_TEST_DELAY_SECONDS", "300")
    try:
        seconds = int(value)
    except ValueError as error:
        raise RuntimeError(
            "WHATSAPP_FOLLOWUP_TEST_DELAY_SECONDS must be an integer"
        ) from error
    if not 30 <= seconds <= 3600:
        raise RuntimeError(
            "WHATSAPP_FOLLOWUP_TEST_DELAY_SECONDS must be between 30 and 3600"
        )
    return seconds


def whatsapp_customer_followup_campaign_id() -> int | None:
    value = os.getenv("WHATSAPP_CUSTOMER_FOLLOWUP_CAMPAIGN_ID")
    if value is None or not value.strip():
        return None
    try:
        campaign_id = int(value)
    except ValueError as error:
        raise RuntimeError(
            "WHATSAPP_CUSTOMER_FOLLOWUP_CAMPAIGN_ID must be a positive integer"
        ) from error
    if campaign_id <= 0:
        raise RuntimeError(
            "WHATSAPP_CUSTOMER_FOLLOWUP_CAMPAIGN_ID must be a positive integer"
        )
    return campaign_id


def whatsapp_followup_text(stage: int) -> str | None:
    if stage not in {1, 2}:
        raise ValueError("Follow-up stage must be 1 or 2")
    value = os.getenv(f"WHATSAPP_FOLLOWUP_STAGE_{stage}_TEXT", "")
    message = value.strip()
    if not message:
        return None
    if len(message) > 4096:
        raise RuntimeError(
            f"WHATSAPP_FOLLOWUP_STAGE_{stage}_TEXT exceeds 4096 characters"
        )
    return message


def whatsapp_followup_template(stage: int) -> dict[str, object] | None:
    if stage not in {1, 2}:
        raise ValueError("Follow-up stage must be 1 or 2")
    prefix = f"WHATSAPP_FOLLOWUP_STAGE_{stage}_TEMPLATE"
    name = os.getenv(f"{prefix}_NAME", "").strip()
    language = os.getenv(f"{prefix}_LANGUAGE", "").strip()
    approval_reference = os.getenv(
        f"{prefix}_APPROVAL_REFERENCE", ""
    ).strip()
    components_value = os.getenv(f"{prefix}_COMPONENTS", "[]")
    if not any((name, language, approval_reference)):
        if components_value.strip() not in {"", "[]"}:
            raise RuntimeError(
                f"{prefix}_COMPONENTS requires a template name and language"
            )
        return None
    if (
        re.fullmatch(r"[a-z][a-z0-9_]{0,255}", name) is None
        or re.fullmatch(r"[a-z]{2,3}(?:_[A-Z]{2})?", language) is None
        or re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,511}",
            approval_reference,
        ) is None
        or ".." in approval_reference
        or "://" in approval_reference
    ):
        raise RuntimeError(
            f"{prefix} name, language, and approval reference are invalid"
        )
    try:
        components = json.loads(components_value)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"{prefix}_COMPONENTS must be valid JSON") from error
    if (
        not isinstance(components, list)
        or len(components) > 10
        or any(not isinstance(component, dict) for component in components)
    ):
        raise RuntimeError(
            f"{prefix}_COMPONENTS must be a JSON array of objects"
        )
    return {
        "name": name,
        "language": language,
        "approval_reference": approval_reference,
        "components": components,
    }


def _boolean_setting(name: str, *, default: bool) -> bool:
    value = os.getenv(name, str(default).lower()).strip().lower()
    if value not in {"true", "false"}:
        raise RuntimeError(f"{name} must be true or false")
    return value == "true"


def _comma_separated_setting(name: str) -> tuple[str, ...]:
    return tuple(
        value.strip()
        for value in os.getenv(name, "").split(",")
        if value.strip()
    )


def jwt_secret_key() -> str:
    """Return the required signing key without exposing it to the frontend."""
    secret = os.getenv("JWT_SECRET_KEY")
    if not secret:
        raise RuntimeError("JWT_SECRET_KEY is not configured")
    return secret


def jwt_access_token_minutes() -> int:
    """Return the access token lifetime in minutes."""
    return int(os.getenv("JWT_ACCESS_TOKEN_MINUTES", "60"))


def meta_app_id() -> str:
    return _required_setting("META_APP_ID")


def meta_app_secret() -> str:
    return _required_setting("META_APP_SECRET")


def instagram_app_id() -> str:
    return _required_setting("INSTAGRAM_APP_ID")


def instagram_app_secret() -> str:
    return _required_setting("INSTAGRAM_APP_SECRET")


def whatsapp_app_secret() -> str:
    return _required_setting("WHATSAPP_APP_SECRET")


def whatsapp_token_encryption_key() -> str:
    return _required_setting("WHATSAPP_TOKEN_ENCRYPTION_KEY")


def whatsapp_embedded_signup_enabled() -> bool:
    return _boolean_setting("WHATSAPP_EMBEDDED_SIGNUP_ENABLED", default=False)


def whatsapp_coexistence_sync_enabled() -> bool:
    return _boolean_setting("WHATSAPP_COEXISTENCE_SYNC_ENABLED", default=False)


def whatsapp_coexistence_outbound_enabled() -> bool:
    return _boolean_setting(
        "WHATSAPP_COEXISTENCE_OUTBOUND_ENABLED",
        default=False,
    )


def whatsapp_embedded_signup_config_id() -> str | None:
    value = os.getenv("WHATSAPP_EMBEDDED_SIGNUP_CONFIG_ID", "").strip()
    return value or None


def whatsapp_expected_coexistence_phone() -> str:
    value = os.getenv("WHATSAPP_COEXISTENCE_EXPECTED_PHONE", "").strip()
    if not re.fullmatch(r"\+[1-9][0-9]{1,14}", value, re.ASCII):
        raise RuntimeError(
            "WHATSAPP_COEXISTENCE_EXPECTED_PHONE must be a valid E.164 number"
        )
    return value


def whatsapp_embedded_signup_graph_api_version() -> str:
    version = os.getenv("WHATSAPP_EMBEDDED_SIGNUP_GRAPH_API_VERSION", "v27.0")
    if not re.fullmatch(r"v\d+\.\d+", version):
        raise RuntimeError(
            "WHATSAPP_EMBEDDED_SIGNUP_GRAPH_API_VERSION must look like v27.0"
        )
    return version


def whatsapp_webhook_verify_token() -> str | None:
    """Return the WhatsApp token, falling back to the shared Meta token."""
    return (
        os.getenv("WHATSAPP_WEBHOOK_VERIFY_TOKEN")
        or os.getenv("META_WEBHOOK_VERIFY_TOKEN")
        or None
    )


def instagram_redirect_uri() -> str:
    return _required_setting("INSTAGRAM_REDIRECT_URI")


def meta_graph_api_version() -> str:
    version = os.getenv("META_GRAPH_API_VERSION", "v25.0")
    if not re.fullmatch(r"v\d+\.\d+", version):
        raise RuntimeError("META_GRAPH_API_VERSION must look like v25.0")
    return version


def meta_leads_app_id() -> str:
    return _required_setting("META_LEADS_APP_ID")


def meta_leads_app_secret() -> str:
    return _required_setting("META_LEADS_APP_SECRET")


def meta_leads_page_access_token() -> str:
    return _required_setting("META_LEADS_PAGE_ACCESS_TOKEN")


def meta_leads_page_id() -> str:
    return _required_setting("META_LEADS_PAGE_ID")


def meta_leads_webhook_verify_token() -> str:
    return _required_setting("META_LEADS_WEBHOOK_VERIFY_TOKEN")


def meta_leads_graph_api_version() -> str:
    version = os.getenv("META_LEADS_GRAPH_API_VERSION", "v25.0")
    if not re.fullmatch(r"v\d+\.\d+", version):
        raise RuntimeError("META_LEADS_GRAPH_API_VERSION must look like v25.0")
    return version


def whatsapp_graph_api_version() -> str:
    version = os.getenv("WHATSAPP_GRAPH_API_VERSION")
    if not version or not re.fullmatch(r"v\d+\.\d+", version):
        raise RuntimeError(
            "WHATSAPP_GRAPH_API_VERSION must be configured like v23.0"
        )
    return version


def instagram_token_encryption_key() -> str:
    return _required_setting("INSTAGRAM_TOKEN_ENCRYPTION_KEY")


def facebook_app_id() -> str:
    return os.getenv("FACEBOOK_APP_ID") or _required_setting("META_APP_ID")


def facebook_app_secret() -> str:
    return os.getenv("FACEBOOK_APP_SECRET") or _required_setting("META_APP_SECRET")


def facebook_config_id() -> str:
    return _required_setting("FACEBOOK_CONFIG_ID")


def facebook_redirect_uri() -> str:
    return _required_setting("FACEBOOK_REDIRECT_URI")


def facebook_token_encryption_key() -> str:
    return (
        os.getenv("FACEBOOK_TOKEN_ENCRYPTION_KEY")
        or _required_setting("INSTAGRAM_TOKEN_ENCRYPTION_KEY")
    )


def frontend_base_url() -> str:
    return os.getenv("FRONTEND_BASE_URL", "http://localhost:3000").rstrip("/")


def _required_setting(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"{name} is not configured")
    return value
