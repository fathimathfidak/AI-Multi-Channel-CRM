"""Admin Facebook Login for Business and Page integration."""

from datetime import datetime, timedelta, timezone
import hashlib
from urllib.parse import parse_qs, urlencode
import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
import requests
from sqlalchemy import text

from backend.auth import admin_user
from backend.config import (
    facebook_app_id,
    facebook_app_secret,
    facebook_config_id,
    facebook_redirect_uri,
    frontend_base_url,
    meta_graph_api_version,
)
from backend.database import engine
from backend.token_encryption import (
    decrypt_facebook_token,
    encrypt_facebook_token,
    validate_facebook_token_encryption_configuration,
)


REQUEST_TIMEOUT_SECONDS = 20
OAUTH_STATE_TTL = timedelta(minutes=10)

admin_router = APIRouter(
    prefix="/admin/settings/integrations/facebook",
    tags=["facebook-integration"],
)
callback_router = APIRouter(tags=["facebook-oauth-callback"])


class FacebookOAuthCallbackRedactionMiddleware:
    """Remove Facebook OAuth callback query values from ASGI access-log scope."""

    def __init__(self, app: Any):
        self.app = app

    async def __call__(
        self, scope: dict[str, Any], receive: Any, send: Any
    ) -> None:
        callback_path = "/integrations/facebook/callback"
        if (
            scope.get("type") == "http"
            and scope.get("path") == callback_path
            and scope.get("query_string")
        ):
            parameters = parse_qs(
                scope["query_string"].decode("latin-1"),
                keep_blank_values=True,
            )
            scope.setdefault("state", {})["facebook_oauth_callback"] = {
                name: values[0]
                for name, values in parameters.items()
                if name in {"state", "code", "error", "error_reason", "error_description"}
                and values
            }
            scope["query_string"] = b""
            scope["raw_path"] = callback_path.encode("ascii")
        await self.app(scope, receive, send)


def _safe_frontend_redirect(result: str) -> RedirectResponse:
    return RedirectResponse(
        f"{frontend_base_url()}/admin/settings/integrations/facebook?"
        f"facebook={result}",
        status_code=303,
    )


def _oauth_settings() -> tuple[str, str, str, str]:
    try:
        return (
            facebook_app_id(),
            facebook_app_secret(),
            facebook_config_id(),
            facebook_redirect_uri(),
        )
    except RuntimeError as error:
        raise HTTPException(
            status_code=503,
            detail="Facebook integration is not configured",
        ) from error


def _consume_state(state: str) -> int:
    state_hash = hashlib.sha256(state.encode("utf-8")).hexdigest()
    with engine.begin() as connection:
        row = connection.execute(
            text(
                "DELETE FROM public.facebook_oauth_states "
                "WHERE state_hash = :state_hash "
                "AND expires_at > CURRENT_TIMESTAMP "
                "RETURNING admin_user_id"
            ),
            {"state_hash": state_hash},
        ).mappings().first()
        if row is None:
            raise HTTPException(
                status_code=400, detail="Invalid or expired OAuth state"
            )
        admin = connection.execute(
            text(
                "SELECT user_id FROM public.users "
                "WHERE user_id = :user_id AND user_type_id = 1 AND status = 1"
            ),
            {"user_id": row["admin_user_id"]},
        ).first()
    if admin is None:
        raise HTTPException(
            status_code=403, detail="OAuth initiator is no longer authorized"
        )
    return int(row["admin_user_id"])


def _json_response(response: requests.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError as error:
        raise RuntimeError("Meta returned an invalid response") from error
    if not response.ok or not isinstance(data, dict) or "error" in data:
        raise RuntimeError("Meta request failed")
    return data


def _exchange_token(code: str) -> list[dict[str, Any]]:
    """Exchange authorization code for user token, long-lived token, and managed Pages."""
    app_id, app_secret, _config_id, redirect_uri = _oauth_settings()
    version = meta_graph_api_version().removeprefix("v")
    try:
        # Step 1: Exchange code for user access token
        user_token_response = requests.post(
            f"https://graph.facebook.com/v{version}/oauth/access_token",
            data={
                "client_id": app_id,
                "client_secret": app_secret,
                "redirect_uri": redirect_uri,
                "code": code,
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        user_token_payload = _json_response(user_token_response)
        short_user_token = user_token_payload.get("access_token")
        if not short_user_token:
            raise RuntimeError("Meta returned incomplete user token payload")

        # Step 2: Exchange for long-lived user token
        long_token_response = requests.get(
            f"https://graph.facebook.com/v{version}/oauth/access_token",
            params={
                "grant_type": "fb_exchange_token",
                "client_id": app_id,
                "client_secret": app_secret,
                "fb_exchange_token": short_user_token,
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        long_token_payload = _json_response(long_token_response)
        long_user_token = long_token_payload.get("access_token") or short_user_token

        # Step 3: Fetch user's managed Facebook Pages
        accounts_response = requests.get(
            f"https://graph.facebook.com/v{version}/me/accounts",
            params={
                "fields": "id,name,access_token,category,tasks",
                "access_token": long_user_token,
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        accounts_payload = _json_response(accounts_response)
        pages = accounts_payload.get("data", [])
        if not isinstance(pages, list):
            pages = []
        return pages
    except (requests.RequestException, ValueError, KeyError, TypeError) as error:
        raise RuntimeError("Facebook authorization could not be completed") from error


def _account_response(row: Any) -> dict[str, Any]:
    external_id = str(row["external_account_id"])
    return {
        "social_account_id": row["social_account_id"],
        "platform": row["platform"],
        "external_account_id_masked": (
            f"****{external_id[-4:]}" if len(external_id) > 4 else "****"
        ),
        "username": row["username"],
        "account_type": row["account_type"],
        "token_expires_at": row["token_expires_at"],
        "granted_scopes": row["granted_scopes"],
        "status": row["status"],
    }


def get_connected_facebook_page(
    social_account_id: int | None = None,
    page_id: str | None = None,
    db_engine: Any = None,
) -> tuple[str, str, int] | None:
    """Return (decrypted_access_token, page_id, social_account_id) for an explicitly selected Facebook Page.

    Never arbitrarily picks a connected Page or the first database record.
    """
    if social_account_id is None and page_id is None:
        return None

    active_engine = db_engine or engine
    with active_engine.connect() as connection:
        if social_account_id is not None:
            row = connection.execute(
                text(
                    "SELECT social_account_id, external_account_id, access_token_encrypted "
                    "FROM public.social_accounts "
                    "WHERE platform = 'Facebook' AND status = 1 "
                    "AND social_account_id = :id "
                    "AND access_token_encrypted IS NOT NULL"
                ),
                {"id": social_account_id},
            ).mappings().first()
        else:
            row = connection.execute(
                text(
                    "SELECT social_account_id, external_account_id, access_token_encrypted "
                    "FROM public.social_accounts "
                    "WHERE platform = 'Facebook' AND status = 1 "
                    "AND external_account_id = :page_id "
                    "AND access_token_encrypted IS NOT NULL"
                ),
                {"page_id": str(page_id)},
            ).mappings().first()

    if not row or not row.get("access_token_encrypted"):
        return None
    try:
        token = decrypt_facebook_token(row["access_token_encrypted"])
        return token, str(row["external_account_id"]), int(row["social_account_id"])
    except RuntimeError:
        return None


def get_active_facebook_accounts(db_engine: Any = None) -> list[dict[str, Any]]:
    """Return all active connected Facebook Pages from database."""
    active_engine = db_engine or engine
    with active_engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT social_account_id, platform, external_account_id, "
                "username, account_type, access_token_encrypted, status "
                "FROM public.social_accounts "
                "WHERE platform = 'Facebook' AND status = 1 "
                "AND access_token_encrypted IS NOT NULL "
                "ORDER BY social_account_id"
            )
        ).mappings().all()
    return [dict(row) for row in rows]


@admin_router.get("")
def facebook_connection_status(
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT social_account_id, platform, external_account_id, "
                "username, account_type, token_expires_at, granted_scopes, status "
                "FROM public.social_accounts WHERE connected_by = :admin_id "
                "AND platform = 'Facebook' AND status = 1 ORDER BY social_account_id"
            ),
            {"admin_id": user["user_id"]},
        ).mappings().all()
    return {
        "connected": bool(rows),
        "accounts": [_account_response(row) for row in rows],
    }


@admin_router.post("/{social_account_id}/subscribe-feed")
def subscribe_facebook_feed(
    social_account_id: int,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    with engine.connect() as connection:
        page = connection.execute(
            text(
                "SELECT social_account_id, external_account_id, "
                "access_token_encrypted "
                "FROM public.social_accounts "
                "WHERE social_account_id = :id AND connected_by = :admin_id "
                "AND platform = 'Facebook' AND status = 1 "
                "AND access_token_encrypted IS NOT NULL"
            ),
            {"id": social_account_id, "admin_id": user["user_id"]},
        ).mappings().first()
    if page is None:
        raise HTTPException(status_code=404, detail="Facebook Page not found")

    try:
        token = decrypt_facebook_token(page["access_token_encrypted"])
    except RuntimeError as error:
        raise HTTPException(
            status_code=409,
            detail="Facebook Page connection needs to be reauthorized",
        ) from error

    try:
        version = meta_graph_api_version().removeprefix("v")
    except RuntimeError as error:
        raise HTTPException(
            status_code=503,
            detail="Facebook Graph API version is misconfigured",
        ) from error

    try:
        response = requests.post(
            f"https://graph.facebook.com/v{version}/"
            f"{page['external_account_id']}/subscribed_apps",
            data={"subscribed_fields": "feed", "access_token": token},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        result = _json_response(response)
    except requests.RequestException as error:
        raise HTTPException(
            status_code=502,
            detail="Unable to contact Meta to subscribe the Facebook Page",
        ) from error
    except RuntimeError as error:
        raise HTTPException(
            status_code=502,
            detail="Meta rejected the Facebook Page feed subscription",
        ) from error

    success = result.get("success")
    if success is not True and not (
        isinstance(success, str) and success.casefold() == "true"
    ):
        raise HTTPException(
            status_code=502,
            detail="Meta did not confirm the Facebook Page feed subscription",
        )

    return {
        "subscribed": True,
        "social_account_id": page["social_account_id"],
        "page_id": page["external_account_id"],
        "subscribed_fields": ["feed"],
    }


@admin_router.get("/connect")
def start_facebook_connection(
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, str]:
    app_id, _app_secret, config_id, redirect_uri = _oauth_settings()
    try:
        validate_facebook_token_encryption_configuration()
        meta_graph_api_version()
    except RuntimeError as error:
        raise HTTPException(
            status_code=503,
            detail="Facebook integration security/configuration is incomplete",
        ) from error

    state = secrets.token_urlsafe(32)
    state_hash = hashlib.sha256(state.encode("utf-8")).hexdigest()
    with engine.begin() as connection:
        connection.execute(
            text(
                "DELETE FROM public.facebook_oauth_states "
                "WHERE expires_at <= CURRENT_TIMESTAMP"
            )
        )
        connection.execute(
            text(
                "INSERT INTO public.facebook_oauth_states "
                "(state_hash, admin_user_id, expires_at) "
                "VALUES (:state_hash, :admin_id, :expires_at)"
            ),
            {
                "state_hash": state_hash,
                "admin_id": user["user_id"],
                "expires_at": datetime.now(timezone.utc) + OAUTH_STATE_TTL,
            },
        )

    version = meta_graph_api_version().removeprefix("v")
    params = {
        "client_id": app_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "config_id": config_id,
        "state": state,
    }
    authorization_url = (
        f"https://www.facebook.com/v{version}/dialog/oauth?" + urlencode(params)
    )
    return {"authorization_url": authorization_url}


@callback_router.get("/integrations/facebook/callback")
def facebook_oauth_callback(request: Request) -> RedirectResponse:
    callback_parameters = request.scope.get("state", {}).get(
        "facebook_oauth_callback", {}
    )
    state = callback_parameters.get("state")
    if not state:
        raise HTTPException(status_code=400, detail="OAuth state is required")
    admin_id = _consume_state(state)
    if callback_parameters.get("error"):
        return _safe_frontend_redirect("denied")
    code = callback_parameters.get("code")
    if not code:
        return _safe_frontend_redirect("failed")

    try:
        pages = _exchange_token(code)
    except (RuntimeError, HTTPException, requests.RequestException, ValueError):
        return _safe_frontend_redirect("failed")

    if not pages:
        return _safe_frontend_redirect("no_pages")

    with engine.begin() as connection:
        for page in pages:
            page_id = str(page.get("id") or "").strip()
            page_name = str(page.get("name") or "Facebook Page").strip()
            page_token = page.get("access_token")
            category = str(page.get("category") or "Page").strip()
            if not page_id or not page_token:
                continue

            encrypted_token = encrypt_facebook_token(page_token)
            existing = connection.execute(
                text(
                    "SELECT social_account_id FROM public.social_accounts "
                    "WHERE platform = 'Facebook' AND external_account_id = :page_id"
                ),
                {"page_id": page_id},
            ).mappings().first()

            if existing:
                connection.execute(
                    text(
                        "UPDATE public.social_accounts SET "
                        "username = :username, "
                        "account_type = :account_type, "
                        "access_token_encrypted = :access_token_encrypted, "
                        "granted_scopes = 'Facebook Login for Business (Page)', "
                        "status = 1, "
                        "connected_by = :admin_id, "
                        "updated_at = CURRENT_TIMESTAMP "
                        "WHERE social_account_id = :id"
                    ),
                    {
                        "id": existing["social_account_id"],
                        "username": page_name,
                        "account_type": category,
                        "access_token_encrypted": encrypted_token,
                        "admin_id": admin_id,
                    },
                )
            else:
                connection.execute(
                    text(
                        "INSERT INTO public.social_accounts "
                        "(platform, external_account_id, username, account_type, "
                        "access_token_encrypted, token_expires_at, granted_scopes, "
                        "status, connected_by, created_at, updated_at) "
                        "VALUES ('Facebook', :page_id, :username, :account_type, "
                        ":access_token_encrypted, NULL, 'Facebook Login for Business (Page)', "
                        "1, :admin_id, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                    ),
                    {
                        "page_id": page_id,
                        "username": page_name,
                        "account_type": category,
                        "access_token_encrypted": encrypted_token,
                        "admin_id": admin_id,
                    },
                )

    return _safe_frontend_redirect("connected")


@admin_router.post("/{social_account_id}/disconnect")
def disconnect_facebook_account(
    social_account_id: int,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, str]:
    with engine.begin() as connection:
        row = connection.execute(
            text(
                "SELECT social_account_id FROM public.social_accounts "
                "WHERE social_account_id = :id AND platform = 'Facebook' "
                "AND connected_by = :admin_id"
            ),
            {"id": social_account_id, "admin_id": user["user_id"]},
        ).first()
        if not row:
            raise HTTPException(
                status_code=404, detail="Facebook account not found"
            )
        connection.execute(
            text(
                "UPDATE public.social_accounts SET "
                "status = 2, "
                "access_token_encrypted = NULL, "
                "updated_at = CURRENT_TIMESTAMP "
                "WHERE social_account_id = :id"
            ),
            {"id": social_account_id},
        )
    return {"status": "disconnected"}
