"""FastAPI application entrypoint for the CRM backend."""

from typing import Any

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import insert, select, text
from sqlalchemy.exc import IntegrityError

from backend.auth import (
    admin_user,
    authenticate_user,
    create_access_token,
    BUSINESS_MANAGER_USER_TYPE_ID,
    password_hash,
    public_user,
    SALES_PERSON_USER_TYPE_ID,
)
from backend.config import cors_origin_regex, cors_origins
from backend.database import engine, users_table
from backend.leads import router as leads_router
from backend.products import (
    category_router as product_categories_router,
    router as products_router,
)
from backend.social_media_posts import router as social_media_posts_router
from backend.instagram_integration import (
    admin_router as instagram_admin_router,
    callback_router as instagram_callback_router,
    InstagramOAuthCallbackRedactionMiddleware,
)
from backend.facebook_integration import (
    admin_router as facebook_admin_router,
    callback_router as facebook_callback_router,
    FacebookOAuthCallbackRedactionMiddleware,
)
from backend.instagram_webhook import router as instagram_webhook_router
from backend.facebook_webhook import router as facebook_webhook_router
from backend.meta_leads_webhook import router as meta_leads_webhook_router
from backend.business_managers import router as business_managers_router
from backend.sales_persons import router as sales_persons_router
from backend.sales import router as sales_router
from backend.settings import router as settings_router
from backend.staff import (
    manual_send_admin_router,
    router as staff_router,
)
from backend.tasks import router as tasks_router
from backend.business_manager_tasks import router as business_manager_tasks_router
from backend.business_manager_dashboard import (
    router as business_manager_dashboard_router,
)
from backend.sales_person_tasks import router as sales_person_tasks_router
from backend.whatsapp_import import router as whatsapp_import_router
from backend.whatsapp_webhook import router as whatsapp_webhook_router
from backend.whatsapp_consent import router as whatsapp_consent_router
from backend.whatsapp_connections import router as whatsapp_connections_router
from backend.whatsapp_embedded_signup import (
    router as whatsapp_embedded_signup_router,
)
from backend.company_reports import router as company_reports_router
from backend.admin_dashboard import router as admin_dashboard_router
from backend.email import router as email_router
from backend.lead_details import router as lead_details_router
from backend.call_recordings import router as call_recordings_router
from backend.lead_scoring.v1.router import router as lead_scoring_router
from backend.routers.google_reviews import router as google_router
from test_meta_lead import app as webhook_app


app: FastAPI = webhook_app
app.title = "Meta Lead CRM Backend"
app.add_middleware(InstagramOAuthCallbackRedactionMiddleware)
app.add_middleware(FacebookOAuthCallbackRedactionMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_origin_regex=cors_origin_regex(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class LoginRequest(BaseModel):
    email: str
    password: str
    login_type: str | None = Field(default=None, pattern="^staff$")


class RegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_name: str = Field(min_length=1)
    last_name: str = Field(min_length=1)
    email: str = Field(min_length=1)
    phone: str = Field(min_length=1)
    password: str = Field(min_length=1)
    user_type_id: int


@app.post("/auth/login")
def login(credentials: LoginRequest) -> dict[str, Any]:
    """Authenticate an active user and return a bearer access token."""
    user = authenticate_user(credentials.email, credentials.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if credentials.login_type == "staff" and user["user_type_id"] not in (
        BUSINESS_MANAGER_USER_TYPE_ID,
        SALES_PERSON_USER_TYPE_ID,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "This login is for Sales Persons and Business Managers only."
            ),
        )
    return {
        "access_token": create_access_token(user),
        "token_type": "bearer",
        "user": public_user(user),
    }


@app.post("/auth/register", status_code=status.HTTP_201_CREATED)
def register_user(registration: RegistrationRequest) -> dict[str, Any]:
    """Create an active public user for one of the supported staff roles."""
    if registration.user_type_id not in (2, 3):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid registration role",
        )

    first_name = registration.first_name.strip()
    last_name = registration.last_name.strip()
    email = registration.email.strip().lower()
    phone = registration.phone.strip()

    if not first_name or not last_name or not phone:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="All registration fields are required",
        )
    if (
        not email
        or "@" not in email
        or email.startswith("@")
        or email.endswith("@")
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid email address",
        )

    values = {
        "first_name": first_name,
        "last_name": last_name,
        "email": email,
        "phone": phone,
        "password": password_hash.hash(registration.password),
        "user_type_id": registration.user_type_id,
    }

    with engine.begin() as connection:
        if connection.execute(
            select(users_table.c.user_id).where(users_table.c.email == email)
        ).first() is not None:
            raise HTTPException(status_code=409, detail="Email already exists")
        try:
            result = connection.execute(users_table.insert().values(**values))
        except IntegrityError as error:
            raise HTTPException(
                status_code=409, detail="Email already exists"
            ) from error

        user_id = int(result.inserted_primary_key[0])
        created_user = connection.execute(
            select(users_table).where(users_table.c.user_id == user_id)
        ).mappings().first()

    if created_user is None:
        raise HTTPException(status_code=500, detail="User creation failed")
    return {"user": public_user(dict(created_user))}


@app.get("/admin/me")
def admin_me(user: dict[str, Any] = Depends(admin_user)) -> dict[str, Any]:
    """Return the authenticated administrator's safe profile."""
    return {"user": public_user(user)}


app.include_router(sales_persons_router)
app.include_router(business_managers_router)
app.include_router(leads_router)
app.include_router(products_router)
app.include_router(product_categories_router)
app.include_router(social_media_posts_router)
app.include_router(instagram_admin_router)
app.include_router(instagram_callback_router)
app.include_router(facebook_admin_router)
app.include_router(facebook_callback_router)
app.include_router(instagram_webhook_router)
app.include_router(facebook_webhook_router)
app.include_router(meta_leads_webhook_router)
app.include_router(sales_router)
app.include_router(settings_router)
app.include_router(staff_router)
app.include_router(manual_send_admin_router)
app.include_router(tasks_router)
app.include_router(business_manager_tasks_router)
app.include_router(business_manager_dashboard_router)
app.include_router(sales_person_tasks_router)
app.include_router(whatsapp_import_router)
app.include_router(whatsapp_webhook_router)
app.include_router(whatsapp_consent_router)
app.include_router(whatsapp_connections_router)
app.include_router(whatsapp_embedded_signup_router)
app.include_router(company_reports_router)
app.include_router(admin_dashboard_router)
app.include_router(email_router)
app.include_router(lead_details_router)
app.include_router(call_recordings_router)
app.include_router(lead_scoring_router)
app.include_router(google_router)

@app.get("/health")
def health() -> dict[str, str]:
    """Report API availability and PostgreSQL connectivity."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:
        return {"status": "ok", "database": "unavailable"}
    return {"status": "ok", "database": "connected"}
