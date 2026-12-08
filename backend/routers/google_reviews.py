import os
import urllib.parse
import httpx
from datetime import datetime
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from sqlalchemy import select, insert, update

from backend.auth import admin_user, create_access_token
from backend.database import (
    engine,
    users_table,
    google_business_accounts_table,
    google_reviews_table,
)
from backend.date_time import (
    attach_timestamp_metadata,
    opt_in_utc_timestamp_metadata,
)

router = APIRouter(prefix="/api/google", tags=["Google Auth & Reviews"])

CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")
CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET")
REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", "http://localhost:8001/api/google/callback")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"
GOOGLE_ACCOUNTS_URL = "https://mybusinessaccountmanagement.googleapis.com/v1/accounts"

SCOPES = [
    "openid",
    "email",
    "profile",
    "https://www.googleapis.com/auth/business.manage",
]


async def get_valid_access_token(acc, client: httpx.AsyncClient) -> str:
    """Returns access token or refreshes it if needed."""
    access_token = acc.access_token
    refresh_token = acc.refresh_token

    # Check validity by pinging userinfo
    test_res = await client.get(
        GOOGLE_USERINFO_URL,
        headers={"Authorization": f"Bearer {access_token}"},
    )

    if test_res.status_code == 401 and refresh_token:
        # Refresh the token
        refresh_res = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": CLIENT_ID,
                "client_secret": CLIENT_SECRET,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        if refresh_res.status_code == 200:
            new_tokens = refresh_res.json()
            access_token = new_tokens["access_token"]
            with engine.begin() as conn:
                opt_in_utc_timestamp_metadata(conn)
                conn.execute(
                    update(google_business_accounts_table)
                    .where(google_business_accounts_table.c.id == acc.id)
                    .values(access_token=access_token, updated_at=datetime.utcnow())
                )
    return access_token


@router.get("/login")
def google_login():
    """Generates OAuth URL for login + Google business management access."""
    if not CLIENT_ID or not CLIENT_SECRET:
        raise HTTPException(status_code=500, detail="Google credentials not configured in .env")

    params = {
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
    }
    return RedirectResponse(f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}")


def is_quota_error(res: httpx.Response) -> bool:
    if res.status_code == 429:
        return True
    try:
        text = res.text
        if (
            "RESOURCE_EXHAUSTED" in text
            or "quota_limit_value: '0'" in text
            or "quota_limit_value" in text
            or "RATE_LIMIT_EXCEEDED" in text
            or "Quota exceeded" in text
        ):
            return True
    except Exception:
        pass
    return False


async def sync_reviews_task(user_id: int):
    """Background helper to sync reviews right after login without blocking response."""
    try:
        with engine.connect() as conn:
            acc_stmt = select(google_business_accounts_table).where(
                google_business_accounts_table.c.user_id == user_id
            )
            acc = conn.execute(acc_stmt).fetchone()

        if not acc:
            return

        async with httpx.AsyncClient() as client:
            token = await get_valid_access_token(acc, client)
            headers = {"Authorization": f"Bearer {token}"}

            acc_res = await client.get(GOOGLE_ACCOUNTS_URL, headers=headers)
            if acc_res.status_code != 200 or is_quota_error(acc_res):
                return

            accounts_data = acc_res.json()
            accounts = accounts_data.get("accounts", [])
            if not accounts:
                return

            account_name = accounts[0]["name"]
            locations_url = f"https://mybusinessbusinessinformation.googleapis.com/v1/{account_name}/locations?readMask=name,title"
            loc_res = await client.get(locations_url, headers=headers)
            if loc_res.status_code != 200 or is_quota_error(loc_res):
                return
            locations_data = loc_res.json()
            locations = locations_data.get("locations", [])

            if not locations:
                return

            location_name = locations[0]["name"]
            location_title = locations[0].get("title", "")

            reviews_url = f"https://mybusiness.googleapis.com/v4/{account_name}/{location_name}/reviews"
            rev_res = await client.get(reviews_url, headers=headers)
            if rev_res.status_code != 200 or is_quota_error(rev_res):
                return

            reviews_data = rev_res.json().get("reviews", [])

        star_map = {"FIVE": 5.0, "FOUR": 4.0, "THREE": 3.0, "TWO": 2.0, "ONE": 1.0}

        with engine.begin() as conn:
            opt_in_utc_timestamp_metadata(conn)
            conn.execute(
                update(google_business_accounts_table)
                .where(google_business_accounts_table.c.user_id == user_id)
                .values(location_id=location_name, location_name=location_title, updated_at=datetime.utcnow())
            )

            for rev in reviews_data:
                rev_id = rev.get("reviewId")
                reviewer = rev.get("reviewer", {})
                rating_str = rev.get("starRating", "FIVE")
                rating = star_map.get(rating_str, 5.0)

                existing = conn.execute(
                    select(google_reviews_table.c.id).where(google_reviews_table.c.review_id == rev_id)
                ).fetchone()

                if not existing:
                    conn.execute(
                        insert(google_reviews_table).values(
                            user_id=user_id,
                            review_id=rev_id,
                            reviewer_name=reviewer.get("displayName", "Anonymous"),
                            reviewer_photo_url=reviewer.get("profilePhotoUrl"),
                            star_rating=rating,
                            comment=rev.get("comment", ""),
                            synced_at=datetime.utcnow(),
                        )
                    )
    except Exception:
        pass


@router.get("/callback")
async def google_callback(
    background_tasks: BackgroundTasks,
    code: str = Query(None),
    error: str = Query(None),
):
    """Handles OAuth response, logs in/registers user, and saves business tokens."""
    if error:
        raise HTTPException(status_code=400, detail=f"Google Error: {error}")
    if not code:
        raise HTTPException(status_code=400, detail="No authorization code received")

    async with httpx.AsyncClient() as client:
        token_res = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": CLIENT_ID,
                "client_secret": CLIENT_SECRET,
                "redirect_uri": REDIRECT_URI,
                "grant_type": "authorization_code",
            },
        )
        if token_res.status_code != 200:
            raise HTTPException(status_code=400, detail="Failed to retrieve Google tokens")
        tokens = token_res.json()

        user_res = await client.get(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        )
        user_info = user_res.json()

    user_email = user_info.get("email")
    first_name = user_info.get("given_name", "Google")
    last_name = user_info.get("family_name", "User")

    with engine.begin() as conn:
        stmt = select(users_table.c.user_id, users_table.c.user_type_id, users_table.c.first_name, users_table.c.last_name).where(users_table.c.email == user_email)
        existing_user = conn.execute(stmt).fetchone()

        if existing_user:
            user_id = existing_user[0]
            user_type_id = existing_user[1]
            first_name = existing_user[2] or first_name
            last_name = existing_user[3] or last_name
            # Update user's fresh tokens
            acc_stmt = select(google_business_accounts_table.c.id).where(
                google_business_accounts_table.c.user_id == user_id
            )
            existing_acc = conn.execute(acc_stmt).fetchone()
            update_data = {
                "access_token": tokens["access_token"],
                "updated_at": datetime.utcnow(),
            }
            if "refresh_token" in tokens:
                update_data["refresh_token"] = tokens["refresh_token"]

            if existing_acc:
                opt_in_utc_timestamp_metadata(conn)
                conn.execute(
                    update(google_business_accounts_table)
                    .where(google_business_accounts_table.c.user_id == user_id)
                    .values(**update_data)
                )
            else:
                opt_in_utc_timestamp_metadata(conn)
                conn.execute(
                    insert(google_business_accounts_table).values(
                        user_id=user_id,
                        access_token=tokens["access_token"],
                        refresh_token=tokens.get("refresh_token"),
                        updated_at=datetime.utcnow(),
                    )
                )
        else:
            user_type_id = 1
            insert_user = insert(users_table).values(
                email=user_email,
                first_name=first_name,
                last_name=last_name,
                password="GOOGLE_OAUTH_ACCOUNT",
                user_type_id=1,
                status=1,
            ).returning(users_table.c.user_id)
            user_id = conn.execute(insert_user).scalar_one()

            opt_in_utc_timestamp_metadata(conn)
            conn.execute(
                insert(google_business_accounts_table).values(
                    user_id=user_id,
                    access_token=tokens["access_token"],
                    refresh_token=tokens.get("refresh_token"),
                    updated_at=datetime.utcnow(),
                )
            )

    background_tasks.add_task(sync_reviews_task, user_id)
    crm_token = create_access_token({
        "user_id": user_id,
        "user_type_id": user_type_id,
        "first_name": first_name,
        "last_name": last_name,
        "email": user_email,
        "status": 1,
    })
    return RedirectResponse(f"{FRONTEND_URL}/dashboard?user_id={user_id}&auth=success&access_token={crm_token}")


@router.get("/reviews/{user_id}")
def get_user_reviews(user_id: int):
    """Fetch stored reviews for the frontend UI."""
    with engine.connect() as conn:
        stmt = (
            select(google_reviews_table)
            .where(google_reviews_table.c.user_id == user_id)
            .order_by(google_reviews_table.c.synced_at.desc())
        )
        rows = conn.execute(stmt).fetchall()
        reviews = [dict(row._mapping) for row in rows]
        reviews = attach_timestamp_metadata(
            conn,
            "public.google_reviews",
            reviews,
            "id",
        )

    return {"reviews": reviews, "total": len(reviews)}


@router.post("/sync-reviews/{user_id}")
async def sync_google_reviews(user_id: int):
    """Explicitly syncs real reviews from Google My Business and caches them in DB."""
    with engine.connect() as conn:
        acc_stmt = select(google_business_accounts_table).where(
            google_business_accounts_table.c.user_id == user_id
        )
        acc = conn.execute(acc_stmt).fetchone()

    if not acc:
        raise HTTPException(status_code=404, detail="Google account not connected for this user")

    try:
        async with httpx.AsyncClient() as client:
            token = await get_valid_access_token(acc, client)
            headers = {"Authorization": f"Bearer {token}"}

            acc_res = await client.get(GOOGLE_ACCOUNTS_URL, headers=headers)
            if is_quota_error(acc_res):
                return {
                    "status": "quota_pending",
                    "message": "Google Business API quota verification is pending for this project. Once approved by Google, live reviews will sync automatically.",
                }
            if acc_res.status_code != 200:
                return {
                    "status": "error",
                    "message": "Unable to fetch Google Business accounts.",
                }

            accounts_data = acc_res.json()
            accounts = accounts_data.get("accounts", [])
            if not accounts:
                return {"status": "no_accounts", "message": "No Google Business Accounts found for this email."}

            account_name = accounts[0]["name"]
            locations_url = f"https://mybusinessbusinessinformation.googleapis.com/v1/{account_name}/locations?readMask=name,title"
            loc_res = await client.get(locations_url, headers=headers)
            if is_quota_error(loc_res):
                return {
                    "status": "quota_pending",
                    "message": "Google Business API quota verification is pending for this project. Once approved by Google, live reviews will sync automatically.",
                }
            if loc_res.status_code != 200:
                return {
                    "status": "error",
                    "message": "Unable to fetch business locations.",
                }
            locations_data = loc_res.json()
            locations = locations_data.get("locations", [])

            if not locations:
                return {"status": "no_locations", "message": "No business locations/stores listed under this account."}

            location_name = locations[0]["name"]
            location_title = locations[0].get("title", "")

            reviews_url = f"https://mybusiness.googleapis.com/v4/{account_name}/{location_name}/reviews"
            rev_res = await client.get(reviews_url, headers=headers)
            if is_quota_error(rev_res):
                return {
                    "status": "quota_pending",
                    "message": "Google Business API quota verification is pending for this project. Once approved by Google, live reviews will sync automatically.",
                }
            if rev_res.status_code != 200:
                return {
                    "status": "error",
                    "message": "Unable to fetch reviews.",
                }

            reviews_data = rev_res.json().get("reviews", [])
    except Exception:
        return {
            "status": "error",
            "message": "Failed to complete Google Business sync. Please try again later.",
        }

    star_map = {"FIVE": 5.0, "FOUR": 4.0, "THREE": 3.0, "TWO": 2.0, "ONE": 1.0}
    saved_count = 0

    with engine.begin() as conn:
        opt_in_utc_timestamp_metadata(conn)
        conn.execute(
            update(google_business_accounts_table)
            .where(google_business_accounts_table.c.user_id == user_id)
            .values(location_id=location_name, location_name=location_title, updated_at=datetime.utcnow())
        )

        for rev in reviews_data:
            rev_id = rev.get("reviewId")
            reviewer = rev.get("reviewer", {})
            rating_str = rev.get("starRating", "FIVE")
            rating = star_map.get(rating_str, 5.0)

            existing = conn.execute(
                select(google_reviews_table.c.id).where(google_reviews_table.c.review_id == rev_id)
            ).fetchone()

            if not existing:
                conn.execute(
                    insert(google_reviews_table).values(
                        user_id=user_id,
                        review_id=rev_id,
                        reviewer_name=reviewer.get("displayName", "Anonymous"),
                        reviewer_photo_url=reviewer.get("profilePhotoUrl"),
                        star_rating=rating,
                        comment=rev.get("comment", ""),
                        synced_at=datetime.utcnow(),
                    )
                )
                saved_count += 1

    return {
        "status": "success",
        "message": f"Successfully synced {saved_count} new reviews!",
        "total_fetched": len(reviews_data),
        "location": location_title,
    }


@router.get("/mobile/reviews")
def get_mobile_user_reviews(user: dict = Depends(admin_user)):
    """Return reviews for the authenticated administrator's own account."""
    return get_user_reviews(user["user_id"])


@router.post("/mobile/sync-reviews")
async def sync_mobile_user_reviews(user: dict = Depends(admin_user)):
    """Sync reviews for the authenticated administrator's own account."""
    return await sync_google_reviews(user["user_id"])