from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.core.pagination import PageParams, build_paginated_response
from app.models.notification import Notification, NotificationType


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def create_daily_notification(
    db: Session,
    *,
    member_id: int,
    notification_type: NotificationType,
    reference_id: int,
    message: str,
    sent_at: datetime | None = None,
) -> Notification | None:
    sent_at = _as_utc(sent_at or utc_now())
    sent_day = sent_at.date().isoformat()
    existing = db.scalar(
        select(Notification).where(
            Notification.member_id == member_id,
            Notification.type == notification_type,
            Notification.reference_id == reference_id,
            func.date(Notification.sent_at) == sent_day,
        )
    )
    if existing:
        return None

    notification = Notification(
        member_id=member_id,
        type=notification_type,
        reference_id=reference_id,
        message=message,
        sent_at=sent_at,
        read=False,
    )
    db.add(notification)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise
    return notification


def list_member_notifications(
    db: Session,
    *,
    member_id: int,
    params: PageParams,
    read: bool | None = None,
    notification_type: NotificationType | None = None,
):
    query = select(Notification).where(Notification.member_id == member_id)
    if read is not None:
        query = query.where(Notification.read.is_(read))
    if notification_type is not None:
        query = query.where(Notification.type == notification_type)

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(
        query.order_by(Notification.sent_at.desc(), Notification.id.desc())
        .offset((params.page - 1) * params.page_size)
        .limit(params.page_size)
    ).all()
    return build_paginated_response(items=items, total=total, params=params)


def mark_notification_read(db: Session, *, member_id: int, notification_id: int) -> Notification:
    notification = db.scalar(
        select(Notification).where(Notification.id == notification_id, Notification.member_id == member_id)
    )
    if not notification:
        raise HTTPException(status_code=404, detail="Notification not found")

    notification.read = True
    db.commit()
    db.refresh(notification)
    return notification
