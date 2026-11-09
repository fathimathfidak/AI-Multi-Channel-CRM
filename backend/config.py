"""Backend configuration loaded from environment variables."""

from dataclasses import dataclass
import json
import os
import re

from dotenv import load_dotenv
from sqlalchemy.engine import URL


load_dotenv()

_WHATSAPP_TEMPLATE_NAME = re.compile(r"^[a-z][a-z0-9_]{0,255}$")
_WHATSAPP_TEMPLATE_LANGUAGE = re.compile(r"^[a-z]{2,3}(?:_[A-Z]{2})?$")
_WHATSAPP_TEMPLATE_APPROVAL_REFERENCE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,511}$"
)
_WHATSAPP_TEMPLATE_PARAMETER_SOURCES = {
    "business_display_name",
    "customer_first_name",
    "followup_message",
    "salesperson_first_name",
}


@dataclass(frozen=True)
class WhatsAppApprovedTemplate:
    name: str
    language: str
    approval_reference: str
    components: tuple[tuple[str, tuple[str, ...]], ...]


def whatsapp_customer_followup_approved_template(
    stage: int,
) -> WhatsAppApprovedTemplate | None:
    """Load an explicitly approved Meta template definition for one stage."""
    if stage not in {1, 2}:
        raise ValueError("WhatsApp follow-up stage must be 1 or 2")
    raw = os.getenv("WHATSAPP_CUSTOMER_FOLLOWUP_APPROVED_TEMPLATES_JSON", "")
    if not raw.strip():
        return None

    def reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result

    try:
        definitions = json.loads(raw, object_pairs_hook=reject_duplicate_keys)
    except (json.JSONDecodeError, ValueError) as error:
        raise RuntimeError(
            "WhatsApp approved-template configuration is invalid"
        ) from error
    if not isinstance(definitions, dict) or set(definitions) - {"1", "2"}:
        raise RuntimeError(
            "WhatsApp approved-template configuration must map stages 1 and 2"
        )

    parsed: dict[str, WhatsAppApprovedTemplate] = {}
    for stage_key, definition in definitions.items():
        if not isinstance(definition, dict) or set(definition) != {
            "name",
            "language",
            "approval_reference",
            "approved",
            "components",
        }:
            raise RuntimeError(
                "Each approved-template entry must provide name, language, "
                "approval_reference, approved, and components"
            )
        name = definition["name"]
        language = definition["language"]
        approval_reference = definition["approval_reference"]
        components = definition["components"]
        if (
            definition["approved"] is not True
            or not isinstance(name, str)
            or _WHATSAPP_TEMPLATE_NAME.fullmatch(name) is None
            or not isinstance(language, str)
            or _WHATSAPP_TEMPLATE_LANGUAGE.fullmatch(language) is None
            or not isinstance(approval_reference, str)
            or _WHATSAPP_TEMPLATE_APPROVAL_REFERENCE.fullmatch(
                approval_reference
            ) is None
            or ".." in approval_reference
            or "://" in approval_reference
            or not isinstance(components, list)
        ):
            raise RuntimeError(
                "WhatsApp approved-template configuration is invalid or "
                "lacks an explicit approval reference"
            )

        parsed_components: list[tuple[str, tuple[str, ...]]] = []
        seen_component_types: set[str] = set()
        for component in components:
            if (
                not isinstance(component, dict)
                or set(component) != {"type", "parameters"}
                or not isinstance(component["type"], str)
                or component["type"] not in {"body", "header"}
                or component["type"] in seen_component_types
                or not isinstance(component["parameters"], list)
            ):
                raise RuntimeError(
                    "WhatsApp approved-template component mapping is invalid"
                )
            seen_component_types.add(component["type"])
            sources: list[str] = []
            for parameter in component["parameters"]:
                if (
                    not isinstance(parameter, dict)
                    or set(parameter) != {"source"}
                    or not isinstance(parameter["source"], str)
                    or parameter["source"]
                    not in _WHATSAPP_TEMPLATE_PARAMETER_SOURCES
                ):
                    raise RuntimeError(
                        "WhatsApp approved-template parameter mapping is "
                        "invalid"
                    )
                sources.append(parameter["source"])
            parsed_components.append((component["type"], tuple(sources)))
        parsed[stage_key] = WhatsAppApprovedTemplate(
            name=name,
            language=language,
            approval_reference=approval_reference,
            components=tuple(parsed_components),
        )
    return parsed.get(str(stage))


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


def cors_origins() -> list[str]:
    """Return configured browser origins for the frontend."""
    value = os.getenv(
        "BACKEND_CORS_ORIGINS",
        "http://localhost:3000,http://localhost:3001",
    )
    return [origin.strip() for origin in value.split(",") if origin.strip()]


def assignment_reminder_intervals() -> tuple[int, int]:
    """Return configured minutes after assignment for call and message reminders."""
    try:
        call_minutes = int(
            os.getenv("ASSIGNMENT_CALL_REMINDER_MINUTES", "1440"))
        message_minutes = int(
            os.getenv("ASSIGNMENT_MESSAGE_REMINDER_MINUTES", "2880"))
    except ValueError as error:
        raise RuntimeError(
            "Assignment reminder intervals must be positive integers"
        ) from error
    if call_minutes <= 0 or message_minutes <= 0:
        raise RuntimeError(
            "Assignment reminder intervals must be positive integers")
    return call_minutes, message_minutes


def whatsapp_customer_followup_campaign_key() -> str:
    """Return the explicitly selected campaign key; blank means not configured."""
    return os.getenv("WHATSAPP_CUSTOMER_FOLLOWUP_CAMPAIGN_KEY", "").strip()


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
    """Return whether customer follow-up sends are explicitly enabled."""
    value = os.getenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "false")
    normalized = value.strip().lower()
    if normalized not in {"true", "false"}:
        raise RuntimeError(
            "WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED must be true or false"
        )
    return normalized == "true"


def whatsapp_customer_followup_settings() -> tuple[int, int, int, str, str]:
    """Return customer follow-up delays, polling interval, and fixed copy."""
    try:
        first_delay = int(
            os.getenv("WHATSAPP_CUSTOMER_FOLLOWUP_FIRST_DELAY_MINUTES", "5")
        )
        second_delay = int(
            os.getenv("WHATSAPP_CUSTOMER_FOLLOWUP_SECOND_DELAY_MINUTES", "10")
        )
        poll_seconds = int(
            os.getenv("WHATSAPP_CUSTOMER_FOLLOWUP_POLL_SECONDS", "5")
        )
    except ValueError as error:
        raise RuntimeError(
            "WhatsApp customer follow-up timings must be positive integers"
        ) from error
    if poll_seconds <= 0:
        raise RuntimeError(
            "WhatsApp customer follow-up polling interval must be "
            "a positive integer"
        )
    if (first_delay, second_delay) != (5, 10):
        raise RuntimeError(
            "WhatsApp customer follow-up delays are fixed at 5 and 10 minutes"
        )

    first_template = os.getenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_FIRST_TEMPLATE",
        "Hi, just checking in to see if you had a chance to review my last "
        "message. Is there anything I can clarify?",
    ).strip()
    second_template = os.getenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_SECOND_TEMPLATE",
        "Hi, I wanted to follow up once more. If you’re still interested, "
        "reply here and I’ll be happy to help.",
    ).strip()
    if (
        not first_template
        or not second_template
        or len(first_template) > 4096
        or len(second_template) > 4096
    ):
        raise RuntimeError(
            "WhatsApp customer follow-up templates must contain "
            "1 to 4096 characters"
        )
    return first_delay, second_delay, poll_seconds, first_template, second_template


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


def whatsapp_webhook_verify_token() -> str | None:
    """Return Meta's canonical verification token with legacy compatibility."""
    return (
        os.getenv("META_WEBHOOK_VERIFY_TOKEN")
        or os.getenv("WHATSAPP_WEBHOOK_VERIFY_TOKEN")
        or None
    )


def instagram_redirect_uri() -> str:
    return _required_setting("INSTAGRAM_REDIRECT_URI")


def meta_graph_api_version() -> str:
    version = os.getenv("META_GRAPH_API_VERSION", "v25.0")
    if not re.fullmatch(r"v\d+\.\d+", version):
        raise RuntimeError("META_GRAPH_API_VERSION must look like v25.0")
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
