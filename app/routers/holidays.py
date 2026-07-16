from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, require_role
from app.core.pagination import PageParams, PaginatedResponse, build_paginated_response, pagination_params
from app.models.holiday import Holiday
from app.models.user import User, UserRole
from app.schemas.holiday import HolidayCreate, HolidayRead
from app.services.audit_service import log_admin_action


router = APIRouter(tags=["holidays"])
admin_router = APIRouter(prefix="/admin", tags=["admin-holidays"], dependencies=[Depends(require_role(UserRole.ADMIN))])


@admin_router.post("/holidays", response_model=HolidayRead, status_code=201)
def create_holiday_route(
    payload: HolidayCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_role(UserRole.ADMIN)),
):
    existing = db.scalar(select(Holiday).where(Holiday.date == payload.date))
    if existing:
        raise HTTPException(status_code=409, detail="Holiday already exists for this date")

    holiday = Holiday(date=payload.date, description=payload.description)
    db.add(holiday)
    db.flush()
    log_admin_action(
        db,
        admin_id=admin.id,
        action="HOLIDAY_CREATED",
        entity_type="Holiday",
        entity_id=holiday.id,
        details={"date": holiday.date.isoformat(), "description": holiday.description},
    )
    db.commit()
    db.refresh(holiday)
    return holiday


@router.get("/holidays", response_model=PaginatedResponse[HolidayRead], dependencies=[Depends(get_current_user)])
def list_holidays_route(
    from_date: date | None = None,
    to_date: date | None = None,
    description: str | None = None,
    params: PageParams = Depends(pagination_params),
    db: Session = Depends(get_db),
):
    query = select(Holiday)
    if from_date is not None:
        query = query.where(Holiday.date >= from_date)
    if to_date is not None:
        query = query.where(Holiday.date <= to_date)
    if description is not None:
        query = query.where(Holiday.description == description)

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(
        query.order_by(Holiday.date.asc(), Holiday.id.asc())
        .offset((params.page - 1) * params.page_size)
        .limit(params.page_size)
    ).all()
    return build_paginated_response(items=items, total=total, params=params)


@admin_router.delete("/holidays/{holiday_id}")
def delete_holiday_route(
    holiday_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_role(UserRole.ADMIN)),
):
    holiday = db.get(Holiday, holiday_id)
    if not holiday:
        raise HTTPException(status_code=404, detail="Holiday not found")

    log_admin_action(
        db,
        admin_id=admin.id,
        action="HOLIDAY_DELETED",
        entity_type="Holiday",
        entity_id=holiday.id,
        details={"date": holiday.date.isoformat(), "description": holiday.description},
    )
    db.delete(holiday)
    db.commit()
    return {"message": "Holiday deleted successfully"}
