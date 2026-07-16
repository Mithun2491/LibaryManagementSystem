from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_role
from app.models.audit_log import AuditLog
from app.models.user import MembershipCategory, User, UserRole
from app.core.pagination import PageParams, PaginatedResponse, build_paginated_response, pagination_params
from app.schemas.audit import AuditLogRead
from app.schemas.user import UserRead, UserSuspendRequest
from app.services.audit_service import log_admin_action


router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_role(UserRole.ADMIN))])


@router.get("/users", response_model=PaginatedResponse[UserRead])
def list_users(
    role: UserRole | None = None,
    membership_category: MembershipCategory | None = None,
    is_suspended: bool | None = None,
    params: PageParams = Depends(pagination_params),
    db: Session = Depends(get_db),
):
    query = select(User).where(User.is_deleted.is_(False))
    if role is not None:
        query = query.where(User.role == role)
    if membership_category is not None:
        query = query.where(User.membership_category == membership_category)
    if is_suspended is not None:
        query = query.where(User.is_suspended.is_(is_suspended))

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(
        query.order_by(User.id).offset((params.page - 1) * params.page_size).limit(params.page_size)
    ).all()
    return build_paginated_response(items=items, total=total, params=params)


@router.patch("/users/{user_id}/suspend", response_model=UserRead)
def suspend_user(user_id: int, payload: UserSuspendRequest, db: Session = Depends(get_db), admin: User = Depends(require_role(UserRole.ADMIN))):
    user = db.get(User, user_id)
    if not user or user.is_deleted:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="User not found")
    user.is_suspended = payload.is_suspended
    log_admin_action(
        db,
        admin_id=admin.id,
        action="MEMBER_SUSPENDED" if payload.is_suspended else "MEMBER_UNSUSPENDED",
        entity_type="User",
        entity_id=user.id,
        details={"is_suspended": payload.is_suspended},
    )
    db.commit()
    db.refresh(user)
    return user


@router.get("/audit-log", response_model=PaginatedResponse[AuditLogRead])
def audit_log(
    action: str | None = None,
    admin_id: int | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    params: PageParams = Depends(pagination_params),
    db: Session = Depends(get_db),
):
    query = select(AuditLog)
    if action is not None:
        query = query.where(AuditLog.action == action)
    if admin_id is not None:
        query = query.where(AuditLog.admin_id == admin_id)
    if from_date is not None:
        query = query.where(AuditLog.created_at >= datetime.combine(from_date, time.min, tzinfo=timezone.utc))
    if to_date is not None:
        query = query.where(AuditLog.created_at < datetime.combine(to_date + timedelta(days=1), time.min, tzinfo=timezone.utc))

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(
        query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .offset((params.page - 1) * params.page_size)
        .limit(params.page_size)
    ).all()
    return build_paginated_response(items=items, total=total, params=params)
