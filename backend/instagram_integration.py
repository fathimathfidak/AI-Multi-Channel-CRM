"""Admin Instagram Business Login and read-only media integration."""

from datetime import datetime, timedelta, timezone
import hashlib
from urllib.parse import parse_qs
import secrets
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
import requests
from sqlalchemy import text

from backend.auth import admin_user
from backend.config import (
    frontend_base_url,
    instagram_app_id,
    instagram_app_secret,
    instagram_redirect_uri,
    meta_graph_api_version,
)
from backend.database import engine
from backend.token_encryption import (
    decrypt_integration_token,
    encrypt_integration_token,
    validate_token_encryption_configuration,
)


REQUEST_TIMEOUT_SECONDS = 20
OAUTH_STATE_TTL = timedelta(minutes=10)
TOKEN_REFRESH_WINDOW = timedelta(days=7)
admin_router = APIRouter(
    prefix="/admin/settings/integrations/instagram",
    tags=["instagram-integration"],
)
callback_router = APIRouter(tags=["instagram-oauth-callback"])


class InstagramOAuthCallbackRedactionMiddleware:
    """Remove OAuth callback query values from ASGI access-log scope."""

    def __init__(self, app: Any):
        self.app = app

    async def __call__(
        self, scope: dict[str, Any], receive: Any, send: Any
    ) -> None:
        callback_path = "/integrations/instagram/callback"
        if (
            scope.get("type") == "http"
            and scope.get("path") == callback_path
            and scope.get("query_string")
        ):
            parameters = parse_qs(
                scope["query_string"].decode("latin-1"),
                keep_blank_values=True,
            )
            scope.setdefault("state", {})["instagram_oauth_callback"] = {
                name: values[0]
                for name, values in parameters.items()
                if name in {"state", "code", "error", "error_reason"}
                and values
            }
            scope["query_string"] = b""
            scope["raw_path"] = callback_path.encode("ascii")
        await self.app(scope, receive, send)


class MediaProductMapping(BaseModel):
    social_account_id: int = Field(gt=0)
    product_id: int = Field(gt=0)


def _safe_frontend_redirect(result: str) -> RedirectResponse:
    return RedirectResponse(
        f"{frontend_base_url()}/admin/settings/integrations/instagram?"
        f"instagram={result}",
        status_code=303,
    )


def _oauth_settings() -> tuple[str, str, str]:
    try:
        return (
            instagram_app_id(),
            instagram_app_secret(),
            instagram_redirect_uri(),
        )
    except RuntimeError as error:
        raise HTTPException(
            status_code=503,
            detail="Instagram integration is not configured",
        ) from error


def _consume_state(state: str) -> int:
    state_hash = hashlib.sha256(state.encode("utf-8")).hexdigest()
    with engine.begin() as connection:
        row = connection.execute(
            text(
                "DELETE FROM public.instagram_oauth_states "
                "WHERE state_hash = :state_hash "
                "AND expires_at > CURRENT_TIMESTAMP "
                "RETURNING admin_user_id"
            ),
            {"state_hash": state_hash},
        ).mappings().first()
        if row is None:
            raise HTTPException(
                status_code=400, detail="Invalid or expired OAuth state")
        admin = connection.execute(
            text(
                "SELECT user_id FROM public.users "
                "WHERE user_id = :user_id AND user_type_id = 1 AND status = 1"
            ),
            {"user_id": row["admin_user_id"]},
        ).first()
    if admin is None:
        raise HTTPException(
            status_code=403, detail="OAuth initiator is no longer authorized")
    return int(row["admin_user_id"])


def _json_response(response: requests.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError as error:
        raise RuntimeError("Meta returned an invalid response") from error
    if not response.ok or not isinstance(data, dict) or "error" in data:
        raise RuntimeError("Meta request failed")
    return data


def _token_data(payload: dict[str, Any]) -> dict[str, Any]:
    data = payload.get("data")
    if isinstance(data, list) and data and isinstance(data[0], dict):
        payload = data[0]
    if not isinstance(payload.get("access_token"), str):
        raise RuntimeError("Meta token response is incomplete")
    return payload


def _exchange_token(
    code: str,
) -> tuple[str, str, str, str, datetime, str]:
    app_id, app_secret, redirect_uri = _oauth_settings()
    try:
        token_exchange_response = requests.post(
            "https://api.instagram.com/oauth/access_token",
            data={
                "client_id": app_id,
                "client_secret": app_secret,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
                "code": code,
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        try:
            token_exchange_data = token_exchange_response.json()
        except ValueError:
            token_exchange_data = {}
        safe_error = {}
        if isinstance(token_exchange_data, dict):
            safe_error = {
                "message": token_exchange_data.get("error_message")
                or token_exchange_data.get("message"),
                "type": token_exchange_data.get("error_type")
                or token_exchange_data.get("type"),
                "code": token_exchange_data.get("error_code")
                or token_exchange_data.get("code"),
            }
        print(
            "Instagram OAuth token exchange: "
            f"status={token_exchange_response.status_code} "
            f"error={safe_error}"
        )
        if not token_exchange_response.ok or not isinstance(token_exchange_data, dict):
            print(
                "Instagram OAuth token exchange request is not successful: "
                f"ok={token_exchange_response.ok} "
                f"is_dict={isinstance(token_exchange_data, dict)}"
            )
        short_payload = _json_response(token_exchange_response)
        short_token_data = _token_data(short_payload)
        short_token = short_token_data["access_token"]
        long_payload = _json_response(requests.get(
            "https://graph.instagram.com/access_token",
            params={
                "grant_type": "ig_exchange_token",
                "client_secret": app_secret,
                "access_token": short_token,
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        ))
        long_token_data = _token_data(long_payload)
        access_token = long_token_data["access_token"]
        expires_in = int(long_token_data.get("expires_in", 0))
        if expires_in <= 0:
            raise RuntimeError("Meta token response has no valid expiry")
        version = meta_graph_api_version().removeprefix("v")
        profile_response = requests.get(
            f"https://graph.instagram.com/v{version}/me",
            params={
                "fields": "user_id,username,account_type",
                "access_token": access_token,
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        try:
            profile_payload = profile_response.json()
        except ValueError:
            profile_payload = {}
        safe_error = {}
        if isinstance(profile_payload, dict):
            safe_error = {
                "message": profile_payload.get("error_message")
                or profile_payload.get("message"),
                "type": profile_payload.get("error_type")
                or profile_payload.get("type"),
                "code": profile_payload.get("error_code")
                or profile_payload.get("code"),
            }
        print(
            "Instagram Graph /me: "
            f"status={profile_response.status_code} "
            f"error={safe_error} "
            f"account_type={profile_payload.get('account_type') if isinstance(profile_payload, dict) else None} "
            f"user_id_present={bool((isinstance(profile_payload, dict) and (profile_payload.get('user_id') or profile_payload.get('id'))))} "
            f"username_present={bool(isinstance(profile_payload, dict) and profile_payload.get('username'))}"
        )
        if not profile_response.ok or not isinstance(profile_payload, dict):
            print(
                "Instagram Graph /me request is not successful: "
                f"ok={profile_response.ok} "
                f"is_dict={isinstance(profile_payload, dict)}"
            )
        profile_payload = _json_response(profile_response)
    except (
        requests.RequestException, ValueError, KeyError, TypeError
    ) as error:
        raise RuntimeError(
            "Instagram authorization could not be completed") from error

    external_account_id = profile_payload.get(
        "user_id") or profile_payload.get("id")
    username = profile_payload.get("username")
    account_type = profile_payload.get("account_type")
    normalized_account_type = (
        str(account_type).strip().casefold() if account_type is not None else ""
    )
    allowed_account_types = {
        "business",
        "creator",
        "media_creator",
    }
    if (
        not external_account_id
        or not username
        or normalized_account_type not in allowed_account_types
    ):
        raise RuntimeError(
            "Meta did not return an Instagram Professional account")
    scopes = short_token_data.get(
        "permissions",
        (
            "instagram_business_basic,"
            "instagram_business_manage_comments,"
            "instagram_business_content_publish"
        ),
    )
    if isinstance(scopes, list):
        scopes = ",".join(str(scope) for scope in scopes)
    expiry = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
    return (
        str(external_account_id),
        str(username),
        str(account_type),
        str(scopes),
        expiry,
        access_token,
    )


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


@admin_router.get("")
def instagram_connection_status(
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    with engine.connect() as connection:
        rows = connection.execute(text(
            "SELECT social_account_id, platform, external_account_id, "
            "username, account_type, token_expires_at, granted_scopes, status "
            "FROM public.social_accounts WHERE connected_by = :admin_id "
            "AND platform = 'Instagram' AND status = 1 ORDER BY social_account_id"
        ), {"admin_id": user["user_id"]}).mappings().all()
    return {
        "connected": bool(rows),
        "accounts": [_account_response(row) for row in rows],
    }


@admin_router.get("/connect")
def start_instagram_connection(
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, str]:
    app_id, _app_secret, redirect_uri = _oauth_settings()
    try:
        validate_token_encryption_configuration()
        meta_graph_api_version()
    except RuntimeError as error:
        raise HTTPException(
            status_code=503,
            detail=(
                "Instagram integration security/configuration is incomplete"
            ),
        ) from error
    state = secrets.token_urlsafe(32)
    state_hash = hashlib.sha256(state.encode("utf-8")).hexdigest()
    with engine.begin() as connection:
        connection.execute(text(
            "DELETE FROM public.instagram_oauth_states "
            "WHERE expires_at <= CURRENT_TIMESTAMP"
        ))
        connection.execute(text(
            "INSERT INTO public.instagram_oauth_states "
            "(state_hash, admin_user_id, expires_at) "
            "VALUES (:state_hash, :admin_id, :expires_at)"
        ), {
            "state_hash": state_hash,
            "admin_id": user["user_id"],
            "expires_at": datetime.now(timezone.utc) + OAUTH_STATE_TTL,
        })
    authorization_url = (
        "https://www.instagram.com/oauth/authorize?"
        + urlencode({
            "client_id": app_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": (
                "instagram_business_basic,"
                "instagram_business_manage_comments,"
                "instagram_business_content_publish"
            ),
            "state": state,
        })
    )
    return {"authorization_url": authorization_url}


@callback_router.get("/integrations/instagram/callback")
def instagram_oauth_callback(request: Request) -> RedirectResponse:
    callback_parameters = request.scope.get("state", {}).get(
        "instagram_oauth_callback", {}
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
        (
            account_id,
            username,
            account_type,
            scopes,
            expires_at,
            access_token,
        ) = _exchange_token(code)
        print(
            "Instagram OAuth exchange succeeded: "
            f"account_id_present={bool(account_id)} "
            f"username_present={bool(username)} "
            f"account_type={account_type}"
        )
        encrypted_token = encrypt_integration_token(access_token)
        print("Instagram token encryption succeeded")
    except (
        RuntimeError,
        HTTPException,
        requests.RequestException,
        ValueError,
        KeyError,
        TypeError,
    ) as error:
        print(
            "Instagram OAuth post-exchange error: "
            f"type={type(error).__name__} message={str(error)}"
        )
        return _safe_frontend_redirect("failed")

    try:
        with engine.begin() as connection:
            existing = connection.execute(text(
                "SELECT social_account_id, connected_by "
                "FROM public.social_accounts "
                "WHERE platform = 'Instagram' "
                "AND external_account_id = :account_id"
            ), {"account_id": account_id}).mappings().first()
            print(
                "Instagram DB lookup result: "
                f"existing_account={existing is not None} "
                f"existing_connected_by={existing['connected_by'] if existing is not None else None}"
            )
            if existing is not None and existing["connected_by"] != admin_id:
                print("Instagram account already in use by another admin")
                return _safe_frontend_redirect("account_in_use")
            if existing is None:
                print("Instagram DB insert starting")
                connection.execute(text(
                    "INSERT INTO public.social_accounts "
                    "(platform, external_account_id, username, account_type, "
                    "access_token_encrypted, token_expires_at, granted_scopes, "
                    "status, connected_by, created_at, updated_at) "
                    "VALUES ('Instagram', :account_id, :username, :account_type, "
                    ":token, :expires_at, :scopes, 1, :admin_id, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ), {
                    "account_id": account_id, "username": username,
                    "account_type": account_type, "token": encrypted_token,
                    "expires_at": expires_at, "scopes": scopes,
                    "admin_id": admin_id,
                })
                print("Instagram DB insert completed")
            else:
                print("Instagram DB update starting")
                connection.execute(text(
                    "UPDATE public.social_accounts SET username = :username, "
                    "account_type = :account_type, "
                    "access_token_encrypted = :token, "
                    "token_expires_at = :expires_at, granted_scopes = :scopes, "
                    "status = 1, updated_at = CURRENT_TIMESTAMP "
                    "WHERE social_account_id = :social_account_id"
                ), {
                    "username": username, "account_type": account_type,
                    "token": encrypted_token, "expires_at": expires_at,
                    "scopes": scopes,
                    "social_account_id": existing["social_account_id"],
                })
                print("Instagram DB update completed")
    except Exception as error:
        print(
            "Instagram DB save error: "
            f"type={type(error).__name__} message={str(error)}"
        )
        return _safe_frontend_redirect("failed")
    print("Instagram OAuth callback completed successfully")
    return _safe_frontend_redirect("connected")


def _get_account(
    connection: Any, social_account_id: int, admin_id: int
) -> Any:
    row = connection.execute(text(
        "SELECT social_account_id, external_account_id, "
        "access_token_encrypted, "
        "token_expires_at, granted_scopes FROM public.social_accounts "
        "WHERE social_account_id = :account_id AND connected_by = :admin_id "
        "AND platform = 'Instagram' AND status = 1"
    ), {
        "account_id": social_account_id,
        "admin_id": admin_id,
    }).mappings().first()
    if row is None:
        raise HTTPException(
            status_code=404, detail="Instagram account not found")
    return row


def _valid_token(account: Any) -> str:
    expires_at = account["token_expires_at"]
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    token = decrypt_integration_token(account["access_token_encrypted"])
    if expires_at - datetime.now(timezone.utc) > TOKEN_REFRESH_WINDOW:
        return token
    try:
        response = requests.get(
            "https://graph.instagram.com/refresh_access_token",
            params={"grant_type": "ig_refresh_token", "access_token": token},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        payload = _json_response(response)
        refreshed_token = payload.get("access_token")
        expires_in = int(payload.get("expires_in", 0))
        if not refreshed_token or expires_in <= 0:
            raise RuntimeError(
                "Instagram token refresh response is incomplete")
    except (
        requests.RequestException, RuntimeError, ValueError, TypeError
    ) as error:
        raise HTTPException(
            status_code=409,
            detail="Instagram connection needs to be reauthorized",
        ) from error
    with engine.begin() as connection:
        connection.execute(text(
            "UPDATE public.social_accounts "
            "SET access_token_encrypted = :token, "
            "token_expires_at = :expires_at, updated_at = CURRENT_TIMESTAMP "
            "WHERE social_account_id = :account_id"
        ), {
            "token": encrypt_integration_token(refreshed_token),
            "expires_at": (
                datetime.now(timezone.utc) + timedelta(seconds=expires_in)
            ),
            "account_id": account["social_account_id"],
        })
    return refreshed_token


@admin_router.post("/{social_account_id}/subscribe-comments")
def subscribe_instagram_comments(
    social_account_id: int,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    """Subscribe an Instagram account to comment webhooks."""
    with engine.connect() as connection:
        account = _get_account(
            connection, social_account_id, user["user_id"]
        )

    if (
        not account["access_token_encrypted"]
        or not account["token_expires_at"]
    ):
        raise HTTPException(
            status_code=409,
            detail="Instagram connection needs to be reauthorized",
        )

    try:
        token = _valid_token(account)
    except RuntimeError as error:
        raise HTTPException(
            status_code=409,
            detail="Instagram connection needs to be reauthorized",
        ) from error

    try:
        version = meta_graph_api_version().removeprefix("v")
    except RuntimeError as error:
        raise HTTPException(
            status_code=503,
            detail="Instagram Graph API version is misconfigured",
        ) from error

    try:
        response = requests.post(
            f"https://graph.instagram.com/v{version}/"
            f"{account['external_account_id']}/subscribed_apps",
            data={
                "subscribed_fields": "comments",
                "access_token": token,
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        result = _json_response(response)
    except requests.RequestException as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "Unable to contact Meta to subscribe Instagram comments"
            ),
        ) from error
    except RuntimeError as error:
        raise HTTPException(
            status_code=502,
            detail="Meta rejected the Instagram comments subscription",
        ) from error

    if result.get("success") is not True:
        raise HTTPException(
            status_code=502,
            detail="Meta did not confirm the Instagram comments subscription",
        )

    return {
        "subscribed": True,
        "social_account_id": account["social_account_id"],
        "instagram_account_id": account["external_account_id"],
        "subscribed_fields": ["comments"],
    }


def _fetch_media_page(
    account: Any, token: str, after: str | None
) -> tuple[list[dict[str, Any]], str | None]:
    version = meta_graph_api_version().removeprefix("v")
    params: dict[str, Any] = {
        "fields": "id,media_type,permalink,timestamp",
        "limit": 50,
        "access_token": token,
    }
    if after:
        params["after"] = after
    response = requests.get(
        f"https://graph.instagram.com/v{version}/"
        f"{account['external_account_id']}/media",
        params=params,
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    payload = _json_response(response)
    data = payload.get("data", [])
    if not isinstance(data, list):
        raise HTTPException(
            status_code=502, detail="Invalid Instagram media response")
    paging = payload.get("paging") or {}
    cursors = paging.get("cursors") or {}
    next_after = cursors.get("after") if paging.get("next") else None
    media = [{
        "media_id": item.get("id"),
        "media_type": item.get("media_type"),
        "permalink": item.get("permalink"),
        "timestamp": item.get("timestamp"),
        "caption": item.get("caption"),
    } for item in data if isinstance(item, dict) and item.get("id")]
    return media, next_after


def _fetch_instagram_media(
    account: Any, after: str | None
) -> tuple[list[dict[str, Any]], str | None]:
    token = _valid_token(account)
    try:
        return _fetch_media_page(account, token, after)
    except (requests.RequestException, RuntimeError) as error:
        raise HTTPException(
            status_code=502, detail="Unable to retrieve Instagram media"
        ) from error


def _ensure_media_belongs_to_account(
    account: Any, token: str, requested_media_id: str
) -> None:
    after: str | None = None
    try:
        while True:
            media, after = _fetch_media_page(account, token, after)
            if any(item["media_id"] == requested_media_id for item in media):
                return
            if not after:
                break
    except (requests.RequestException, RuntimeError) as error:
        raise HTTPException(
            status_code=502,
            detail="Unable to verify media belongs to the selected account",
        ) from error
    raise HTTPException(
        status_code=422,
        detail="Instagram media does not belong to the selected account",
    )


@admin_router.get("/media")
def list_instagram_media(
    social_account_id: int = Query(gt=0),
    after: str | None = None,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    with engine.connect() as connection:
        account = _get_account(connection, social_account_id, user["user_id"])
    media, next_after = _fetch_instagram_media(account, after)
    with engine.connect() as connection:
        for item in media:
            mapped = connection.execute(text(
                "SELECT p.product_id, p.product_name "
                "FROM public.social_media_posts AS s "
                "JOIN public.products AS p ON p.product_id = s.product_id "
                "WHERE s.platform = 'Instagram' "
                "AND s.external_post_id = :media_id"
            ), {"media_id": item["media_id"]}).mappings().first()
            item["mapped_product_id"] = (
                mapped["product_id"] if mapped else None
            )
            item["mapped_product_name"] = (
                mapped["product_name"] if mapped else None
            )
    return {"media": media, "next_after": next_after}


@admin_router.post("/media/{media_id}/map")
def map_instagram_media_to_product(
    media_id: str,
    mapping: MediaProductMapping,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    with engine.connect() as connection:
        account = _get_account(
            connection, mapping.social_account_id, user["user_id"])
        product = connection.execute(text(
            "SELECT product_id FROM public.products "
            "WHERE product_id = :product_id"
        ), {"product_id": mapping.product_id}).first()
    if product is None:
        raise HTTPException(status_code=422, detail="Invalid product_id")
    token = _valid_token(account)
    _ensure_media_belongs_to_account(account, token, media_id)
    version = meta_graph_api_version().removeprefix("v")
    try:
        response = requests.get(
            f"https://graph.instagram.com/v{version}/{media_id}",
            params={
                "fields": "id,media_type,permalink,timestamp",
                "access_token": token,
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        media = _json_response(response)
    except (requests.RequestException, RuntimeError) as error:
        raise HTTPException(
            status_code=502,
            detail="Unable to verify Instagram media",
        ) from error
    if str(media.get("id")) != media_id:
        raise HTTPException(
            status_code=422, detail="Instagram media ID mismatch")

    title = (media.get("caption") or "").strip()[:255] or None
    with engine.begin() as connection:
        existing = connection.execute(text(
            "SELECT social_post_id FROM public.social_media_posts "
            "WHERE platform = 'Instagram' AND external_post_id = :media_id"
        ), {"media_id": media_id}).mappings().first()
        if existing:
            connection.execute(text(
                "UPDATE public.social_media_posts "
                "SET product_id = :product_id, "
                "social_account_id = :account_id, post_title = :title, "
                "post_url = :url, status = 1, "
                "updated_at = timezone('UTC', CURRENT_TIMESTAMP) "
                "WHERE social_post_id = :post_id"
            ), {
                "product_id": mapping.product_id,
                "account_id": mapping.social_account_id,
                "title": title, "url": media.get("permalink"),
                "post_id": existing["social_post_id"],
            })
            post_id = existing["social_post_id"]
        else:
            created = connection.execute(text(
                "INSERT INTO public.social_media_posts "
                "(product_id, platform, external_post_id, post_title, "
                "post_url, "
                "status, social_account_id) "
                "VALUES (:product_id, 'Instagram', :media_id, :title, "
                ":url, 1, :account_id) "
                "RETURNING social_post_id"
            ), {
                "product_id": mapping.product_id, "media_id": media_id,
                "title": title, "url": media.get("permalink"),
                "account_id": mapping.social_account_id,
            }).mappings().first()
            post_id = created["social_post_id"]
    return {"social_post_id": post_id, "product_id": mapping.product_id}


@admin_router.post("/{social_account_id}/disconnect")
def disconnect_instagram(
    social_account_id: int,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, bool]:
    with engine.begin() as connection:
        result = connection.execute(text(
            "UPDATE public.social_accounts SET status = 2, "
            "access_token_encrypted = NULL, token_expires_at = NULL, "
            "updated_at = CURRENT_TIMESTAMP "
            "WHERE social_account_id = :account_id "
            "AND connected_by = :admin_id "
            "AND platform = 'Instagram' AND status = 1"
        ), {"account_id": social_account_id, "admin_id": user["user_id"]})
    if result.rowcount != 1:
        raise HTTPException(
            status_code=404, detail="Instagram account not found")
    return {"disconnected": True}
