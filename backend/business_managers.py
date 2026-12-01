"""Business Manager administration routes for the CRM backend."""

from datetime import datetime, timezone
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import exists, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from backend.auth import admin_user, password_hash
from backend.database import (
    business_manager_assignments_table,
    engine,
    users_table,
)


BUSINESS_MANAGER_USER_TYPE_ID = 2
router = APIRouter(prefix="/admin/business-managers",
                   tags=["business-managers"])


class BusinessManagerInput(BaseModel):
    first_name: str
    last_name: str | None = None
    email: str
    phone: str | None = None
    password: str
    confirm_password: str
    status: int = 1


class BusinessManagerUpdate(BaseModel):
    first_name: str
    last_name: str | None = None
    email: str
    phone: str | None = None
    status: int


class BusinessManagerResponse(BaseModel):
    user_id: int
    first_name: str
    last_name: str | None
    email: str
    phone: str | None
    status: int


class SalesPersonAssignmentInput(BaseModel):
    sales_person_id: int
    comments: str | None = None


def _business_manager_response(row: Any) -> dict[str, Any]:
    return BusinessManagerResponse(
        user_id=row["user_id"],
        first_name=row["first_name"],
        last_name=row["last_name"],
        email=row["email"],
        phone=row["phone"],
        status=row["status"],
    ).model_dump(mode="json")


def _is_valid_name(value: str) -> bool:
    return bool(re.fullmatch(r"[^\W\d_]+(?: +[^\W\d_]+)*", value))


def _is_valid_email(value: str) -> bool:
    return bool(re.fullmatch(
        r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+"
        r"(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*@"
        r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
        r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*"
        r"\.[A-Za-z]{2,}",
        value,
    ))


def _validate_profile(
    first_name: str,
    last_name: str | None,
    email: str,
) -> tuple[str, str | None, str]:
    first_name = first_name.strip()
    last_name = last_name.strip() if last_name else None
    last_name = last_name or None
    email = email.strip().lower()
    if not first_name:
        raise HTTPException(status_code=422, detail="First name is required")
    if not _is_valid_name(first_name):
        raise HTTPException(
            status_code=422,
            detail="Please enter a valid first name using letters only.",
        )
    if last_name is not None and not _is_valid_name(last_name):
        raise HTTPException(
            status_code=422,
            detail="Please enter a valid last name using letters only.",
        )
    if not _is_valid_email(email):
        raise HTTPException(
            status_code=422,
            detail="Please enter a valid email address.",
        )
    return first_name, last_name, email


def _active_business_manager(connection: Any, user_id: int) -> bool:
    return connection.execute(select(users_table.c.user_id).where(
        users_table.c.user_id == user_id,
        users_table.c.user_type_id == BUSINESS_MANAGER_USER_TYPE_ID,
        users_table.c.status == 1,
    )).first() is not None


def _active_sales_person(connection: Any, user_id: int) -> bool:
    return connection.execute(select(users_table.c.user_id).where(
        users_table.c.user_id == user_id,
        users_table.c.user_type_id == 3,
        users_table.c.status == 1,
    )).first() is not None


def _assignment_people_statement(business_manager_id: int):
    return (
        select(
            users_table.c.user_id,
            users_table.c.first_name,
            users_table.c.last_name,
            users_table.c.email,
            users_table.c.phone,
        )
        .select_from(
            business_manager_assignments_table.join(
                users_table,
                business_manager_assignments_table.c.sales_person_id
                == users_table.c.user_id,
            )
        )
        .where(
            business_manager_assignments_table.c.business_manager_id
            == business_manager_id,
            business_manager_assignments_table.c.unassigned_at.is_(None),
        )
        .order_by(users_table.c.first_name, users_table.c.last_name)
    )


def _sales_person_response(row: Any) -> dict[str, Any]:
    return {
        "user_id": row["user_id"],
        "first_name": row["first_name"],
        "last_name": row["last_name"],
        "email": row["email"],
        "phone": row["phone"],
    }


@router.get("")
def admin_business_managers(
    _user: dict[str, Any] = Depends(admin_user),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=50),
    include_archived: bool = Query(False),
    search: str | None = Query(None, max_length=200),
    status: str = Query("all", pattern="^(all|active|inactive)$"),
) -> dict[str, Any]:
    """Return BUSINESS_MANAGER users from the public.users table."""
    status_filter = (0, 1, 2) if include_archived else (1, 2)
    filters = [
        users_table.c.user_type_id == BUSINESS_MANAGER_USER_TYPE_ID,
        users_table.c.status.in_(status_filter),
    ]
    if status == "active":
        filters.append(users_table.c.status == 1)
    elif status == "inactive":
        inactive_statuses = (0, 2) if include_archived else (2,)
        filters.append(users_table.c.status.in_(inactive_statuses))
    if search:
        term = search.strip()
        if term:
            pattern = f"%{term}%"
            search_filters = [
                users_table.c.first_name.ilike(pattern, escape="\\"),
                users_table.c.last_name.ilike(pattern, escape="\\"),
                func.concat_ws(
                    " ",
                    users_table.c.first_name,
                    users_table.c.last_name,
                ).ilike(pattern, escape="\\"),
                users_table.c.email.ilike(pattern, escape="\\"),
                users_table.c.phone.ilike(pattern, escape="\\"),
            ]
            digits = re.sub(r"\D", "", term)
            if digits:
                search_filters.append(
                    func.regexp_replace(
                        users_table.c.phone,
                        "[^0-9]",
                        "",
                        "g",
                    ).ilike(f"%{digits}%", escape="\\")
                )
            filters.append(or_(*search_filters))
    statement = (
        select(
            users_table.c.user_id,
            users_table.c.first_name,
            users_table.c.last_name,
            users_table.c.email,
            users_table.c.phone,
            users_table.c.status,
        )
        .where(*filters)
        .order_by(users_table.c.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    count_statement = select(func.count(users_table.c.user_id)).where(*filters)
    with engine.connect() as connection:
        rows = connection.execute(statement).mappings().all()
        total_count = int(connection.execute(count_statement).scalar_one())
    total_pages = (total_count + page_size - 1) // page_size
    return {
        "business_managers": [_business_manager_response(row) for row in rows],
        "current_page": page,
        "page_size": page_size,
        "total_count": total_count,
        "total_pages": total_pages,
        "has_next": page < total_pages,
        "has_previous": page > 1 and total_pages > 0,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_admin_business_manager(
    business_manager: BusinessManagerInput,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    """Create a BUSINESS_MANAGER user owned by the current administrator."""
    first_name, last_name, email = _validate_profile(
        business_manager.first_name,
        business_manager.last_name,
        business_manager.email,
    )
    phone = business_manager.phone.strip() if business_manager.phone else None
    if not business_manager.password:
        raise HTTPException(status_code=422, detail="Password is required")
    if business_manager.password != business_manager.confirm_password:
        raise HTTPException(status_code=422, detail="Passwords do not match")
    if business_manager.status not in (1, 2):
        raise HTTPException(
            status_code=422, detail="Invalid business manager status")

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    values = {
        "first_name": first_name,
        "last_name": last_name,
        "email": email,
        "phone": phone,
        "password": password_hash.hash(business_manager.password),
        "user_type_id": BUSINESS_MANAGER_USER_TYPE_ID,
        "status": business_manager.status,
        "created_at": now,
        "updated_at": now,
        "created_by": user["user_id"],
        "updated_by": user["user_id"],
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
                status_code=409, detail="Email already exists") from error
        user_id = int(result.inserted_primary_key[0])

    return {"business_manager": _business_manager_response({
        "user_id": user_id,
        "first_name": first_name,
        "last_name": last_name,
        "email": email,
        "phone": phone,
        "status": business_manager.status,
    })}


@router.get("/{user_id}")
def get_admin_business_manager(
    user_id: int,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    statement = select(
        users_table.c.user_id,
        users_table.c.first_name,
        users_table.c.last_name,
        users_table.c.email,
        users_table.c.phone,
        users_table.c.status,
    ).where(
        users_table.c.user_id == user_id,
        users_table.c.user_type_id == BUSINESS_MANAGER_USER_TYPE_ID,
    )
    with engine.connect() as connection:
        row = connection.execute(statement).mappings().first()
    if row is None:
        raise HTTPException(
            status_code=404, detail="Business Manager not found")
    return {"business_manager": _business_manager_response(row)}


@router.patch("/{user_id}")
def update_admin_business_manager(
    user_id: int,
    business_manager: BusinessManagerUpdate,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    first_name, last_name, email = _validate_profile(
        business_manager.first_name,
        business_manager.last_name,
        business_manager.email,
    )
    phone = business_manager.phone.strip() if business_manager.phone else None
    if business_manager.status not in (1, 2):
        raise HTTPException(
            status_code=422, detail="Invalid business manager status")

    with engine.begin() as connection:
        target = connection.execute(select(users_table.c.user_id).where(
            users_table.c.user_id == user_id,
            users_table.c.user_type_id == BUSINESS_MANAGER_USER_TYPE_ID,
        )).first()
        if target is None:
            raise HTTPException(
                status_code=404, detail="Business Manager not found")
        duplicate = connection.execute(select(users_table.c.user_id).where(
            users_table.c.email == email,
            users_table.c.user_id != user_id,
        )).first()
        if duplicate is not None:
            raise HTTPException(status_code=409, detail="Email already exists")
        try:
            result = connection.execute(update(users_table).where(
                users_table.c.user_id == user_id,
                users_table.c.user_type_id == BUSINESS_MANAGER_USER_TYPE_ID,
            ).values(
                first_name=first_name,
                last_name=last_name,
                email=email,
                phone=phone,
                status=business_manager.status,
                updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
                updated_by=user["user_id"],
            ))
        except IntegrityError as error:
            raise HTTPException(
                status_code=409, detail="Email already exists") from error
        if result.rowcount != 1:
            raise HTTPException(
                status_code=404, detail="Business Manager not found")
        row = connection.execute(select(users_table).where(
            users_table.c.user_id == user_id)).mappings().one()
    return {"business_manager": _business_manager_response(row)}


@router.delete("/{user_id}")
def delete_admin_business_manager(
    user_id: int,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    """Soft-delete one BUSINESS_MANAGER without removing its history."""
    with engine.begin() as connection:
        result = connection.execute(
            update(users_table)
            .where(
                users_table.c.user_id == user_id,
                users_table.c.user_type_id == BUSINESS_MANAGER_USER_TYPE_ID,
            )
            .values(
                status=0,
                updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
                updated_by=_user["user_id"],
            )
        )
        if result.rowcount != 1:
            raise HTTPException(
                status_code=404, detail="Business Manager not found")
    return {"deleted": True, "user_id": user_id}


@router.get("/{business_manager_id}/assignments")
def list_business_manager_assignments(
    business_manager_id: int,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, list[dict[str, Any]]]:
    """Return active assignments and eligible unassigned Sales Persons."""
    with engine.connect() as connection:
        if not _active_business_manager(connection, business_manager_id):
            raise HTTPException(
                status_code=404, detail="Active Business Manager not found")
        assigned_rows = connection.execute(
            _assignment_people_statement(business_manager_id)
        ).mappings().all()
        assigned_ids = {row["user_id"] for row in assigned_rows}
        sales_rows = connection.execute(select(
            users_table.c.user_id,
            users_table.c.first_name,
            users_table.c.last_name,
            users_table.c.email,
            users_table.c.phone,
        ).where(
            users_table.c.user_type_id == 3,
            users_table.c.status == 1,
            ~exists(select(business_manager_assignments_table.c.id).where(
                business_manager_assignments_table.c.sales_person_id
                == users_table.c.user_id,
                business_manager_assignments_table.c.unassigned_at.is_(None),
            )),
        ).order_by(
            users_table.c.first_name, users_table.c.last_name
        )).mappings().all()
    return {
        "assigned_sales_persons": [
            _sales_person_response(row) for row in assigned_rows
        ],
        "available_sales_persons": [
            _sales_person_response(row)
            for row in sales_rows
            if row["user_id"] not in assigned_ids
        ],
    }


@router.post(
    "/{business_manager_id}/assignments",
    status_code=status.HTTP_201_CREATED,
)
def assign_sales_person_to_business_manager(
    business_manager_id: int,
    assignment: SalesPersonAssignmentInput,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    """Create one active manual Sales Person assignment."""
    assigned_at = datetime.now(timezone.utc).replace(tzinfo=None)
    with engine.begin() as connection:
        if not _active_business_manager(connection, business_manager_id):
            raise HTTPException(
                status_code=409, detail="Business Manager is not active")
        if not _active_sales_person(connection, assignment.sales_person_id):
            raise HTTPException(
                status_code=409, detail="Sales Person is not active")
        duplicate = connection.execute(select(
            business_manager_assignments_table.c.id,
        ).where(
            business_manager_assignments_table.c.business_manager_id
            == business_manager_id,
            business_manager_assignments_table.c.sales_person_id
            == assignment.sales_person_id,
            business_manager_assignments_table.c.unassigned_at.is_(None),
        )).first()
        if duplicate is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Sales Person is already assigned to this Business Manager"
                ),
            )
        active_assignment = connection.execute(select(
            business_manager_assignments_table.c.id,
        ).where(
            business_manager_assignments_table.c.sales_person_id
            == assignment.sales_person_id,
            business_manager_assignments_table.c.unassigned_at.is_(None),
        )).first()
        if active_assignment is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Sales Person is already assigned to another "
                    "Business Manager."
                ),
            )
        try:
            result = connection.execute(insert(
                business_manager_assignments_table,
            ).values(
                business_manager_id=business_manager_id,
                sales_person_id=assignment.sales_person_id,
                assigned_type_id=1,
                assigned_at=assigned_at,
                unassigned_at=None,
                comments=assignment.comments,
            ))
        except IntegrityError as error:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Sales Person is already assigned to another "
                    "Business Manager."
                ),
            ) from error
    return {
        "assigned": True,
        "assignment_id": result.inserted_primary_key[0],
        "business_manager_id": business_manager_id,
        "sales_person_id": assignment.sales_person_id,
        "assigned_type_id": 1,
    }


@router.delete("/{business_manager_id}/assignments/{sales_person_id}")
def unassign_sales_person_from_business_manager(
    business_manager_id: int,
    sales_person_id: int,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    """Close an active assignment while retaining its audit history."""
    with engine.begin() as connection:
        result = connection.execute(update(
            business_manager_assignments_table,
        ).where(
            business_manager_assignments_table.c.business_manager_id
            == business_manager_id,
            business_manager_assignments_table.c.sales_person_id
            == sales_person_id,
            business_manager_assignments_table.c.unassigned_at.is_(None),
        ).values(
            unassigned_at=datetime.now(timezone.utc).replace(tzinfo=None),
        ))
        if result.rowcount != 1:
            raise HTTPException(
                status_code=404, detail="Active assignment not found")
    return {
        "unassigned": True,
        "business_manager_id": business_manager_id,
        "sales_person_id": sales_person_id,
    }
