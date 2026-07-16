from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.core.pagination import PageParams, build_paginated_response
from app.models.book import Book, BookCopy, BookCopyStatus
from app.models.borrow import BorrowRecord
from app.models.notification import NotificationType
from app.models.reservation import Reservation, ReservationStatus
from app.models.user import User
from app.services.notification_service import create_daily_notification


HOLD_WINDOW_HOURS = 48


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _member_has_borrowed_after_fulfillment(db: Session, reservation: Reservation) -> bool:
    if reservation.fulfilled_at is None:
        return False
    borrowed = db.scalar(
        select(BorrowRecord.id)
        .join(BookCopy, BorrowRecord.copy_id == BookCopy.id)
        .where(
            BorrowRecord.member_id == reservation.member_id,
            BookCopy.book_id == reservation.book_id,
            BorrowRecord.borrowed_at >= reservation.fulfilled_at,
        )
        .limit(1)
    )
    return borrowed is not None


def _list_active_reservations(db: Session, *, member_id: int) -> list[Reservation]:
    reservations = db.scalars(
        select(Reservation)
        .where(Reservation.member_id == member_id, Reservation.status.in_([ReservationStatus.PENDING, ReservationStatus.FULFILLED]))
        .order_by(Reservation.id)
    ).all()
    active: list[Reservation] = []
    for reservation in reservations:
        if reservation.status == ReservationStatus.PENDING:
            active.append(reservation)
        elif not _member_has_borrowed_after_fulfillment(db, reservation):
            active.append(reservation)
    return active


def renumber_pending_reservations(db: Session, *, book_id: int) -> None:
    pending = db.scalars(
        select(Reservation)
        .where(Reservation.book_id == book_id, Reservation.status == ReservationStatus.PENDING)
        .order_by(Reservation.queue_position.asc(), Reservation.id.asc())
    ).all()
    for index, reservation in enumerate(pending, start=1):
        reservation.queue_position = index


def create_reservation(db: Session, *, member: User, book_id: int) -> Reservation:
    book = db.scalar(select(Book).where(Book.id == book_id, Book.is_deleted.is_(False)))
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")

    available_copies = db.scalar(
        select(func.count(BookCopy.id)).where(BookCopy.book_id == book_id, BookCopy.status == BookCopyStatus.AVAILABLE)
    )
    if available_copies > 0:
        raise HTTPException(status_code=400, detail="Copies are available for this book, please borrow it instead")

    active_reservations = _list_active_reservations(db, member_id=member.id)
    if len(active_reservations) >= 2:
        raise HTTPException(status_code=400, detail="You cannot have more than 2 active reservations at once")

    duplicate = next((reservation for reservation in active_reservations if reservation.book_id == book_id), None)
    if duplicate:
        raise HTTPException(status_code=400, detail="You already have an active reservation for this book")

    queue_position = (
        db.scalar(
            select(func.count(Reservation.id)).where(
                Reservation.book_id == book_id,
                Reservation.status == ReservationStatus.PENDING,
            )
        )
        + 1
    )
    reservation = Reservation(
        member_id=member.id,
        book_id=book_id,
        status=ReservationStatus.PENDING,
        queue_position=queue_position,
        created_at=utc_now(),
    )
    db.add(reservation)
    db.commit()
    db.refresh(reservation)
    return reservation


def cancel_reservation(db: Session, *, member: User, reservation_id: int) -> Reservation:
    reservation = db.scalar(select(Reservation).where(Reservation.id == reservation_id, Reservation.member_id == member.id))
    if not reservation:
        raise HTTPException(status_code=404, detail="Reservation not found")
    if reservation.status != ReservationStatus.PENDING:
        raise HTTPException(status_code=400, detail="Only pending reservations can be cancelled")

    reservation.status = ReservationStatus.CANCELLED
    db.flush()
    renumber_pending_reservations(db, book_id=reservation.book_id)
    db.commit()
    db.refresh(reservation)
    return reservation


def list_member_reservations(
    db: Session,
    *,
    member_id: int,
    params: PageParams,
    status: ReservationStatus | None = None,
):
    query = select(Reservation).where(Reservation.member_id == member_id)
    if status is not None:
        query = query.where(Reservation.status == status)

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(
        query.order_by(Reservation.created_at.desc(), Reservation.id.desc())
        .offset((params.page - 1) * params.page_size)
        .limit(params.page_size)
    ).all()
    return build_paginated_response(items=items, total=total, params=params)


def fulfill_next_reservation_for_copy(
    db: Session,
    *,
    book_id: int,
    copy_id: int,
    now: datetime | None = None,
) -> Reservation | None:
    now = _as_utc(now or utc_now())
    while True:
        next_reservation = db.scalar(
            select(Reservation)
            .where(Reservation.book_id == book_id, Reservation.status == ReservationStatus.PENDING)
            .order_by(Reservation.queue_position.asc(), Reservation.id.asc())
            .limit(1)
        )
        if next_reservation is None:
            copy = db.get(BookCopy, copy_id)
            if copy:
                copy.status = BookCopyStatus.AVAILABLE
            return None

        result = db.execute(
            update(Reservation)
            .where(
                Reservation.id == next_reservation.id,
                Reservation.status == ReservationStatus.PENDING,
                Reservation.queue_position == 1,
            )
            .values(
                status=ReservationStatus.FULFILLED,
                fulfilled_at=now,
                hold_expires_at=now + timedelta(hours=HOLD_WINDOW_HOURS),
                notified_at=now,
            )
        )
        if result.rowcount == 0:
            db.expire_all()
            continue

        fulfilled = db.get(Reservation, next_reservation.id)
        copy = db.get(BookCopy, copy_id)
        if copy:
            copy.status = BookCopyStatus.ON_HOLD
        renumber_pending_reservations(db, book_id=book_id)
        create_daily_notification(
            db,
            member_id=fulfilled.member_id,
            notification_type=NotificationType.RESERVATION_READY,
            reference_id=fulfilled.id,
            message="Your reserved book is ready for pickup.",
            sent_at=now,
        )
        return fulfilled


def get_active_fulfilled_reservation(db: Session, *, member_id: int, book_id: int, now: datetime | None = None) -> Reservation | None:
    now = _as_utc(now or utc_now())
    reservations = db.scalars(
        select(Reservation)
        .where(
            Reservation.member_id == member_id,
            Reservation.book_id == book_id,
            Reservation.status == ReservationStatus.FULFILLED,
            Reservation.hold_expires_at.is_not(None),
            Reservation.hold_expires_at >= now,
        )
        .order_by(Reservation.fulfilled_at.asc(), Reservation.id.asc())
    ).all()
    for reservation in reservations:
        if not _member_has_borrowed_after_fulfillment(db, reservation):
            return reservation
    return None


def process_expired_reservations(db: Session, *, now: datetime | None = None) -> list[Reservation]:
    now = _as_utc(now or utc_now())
    candidates = db.scalars(
        select(Reservation)
        .where(
            Reservation.status == ReservationStatus.FULFILLED,
            Reservation.hold_expires_at.is_not(None),
            Reservation.hold_expires_at < now,
        )
        .order_by(Reservation.hold_expires_at.asc(), Reservation.id.asc())
    ).all()

    expired: list[Reservation] = []
    for reservation in candidates:
        if _member_has_borrowed_after_fulfillment(db, reservation):
            continue

        result = db.execute(
            update(Reservation)
            .where(Reservation.id == reservation.id, Reservation.status == ReservationStatus.FULFILLED)
            .values(status=ReservationStatus.EXPIRED)
        )
        if result.rowcount == 0:
            continue

        expired_reservation = db.get(Reservation, reservation.id)
        copy = db.scalar(
            select(BookCopy)
            .where(BookCopy.book_id == reservation.book_id, BookCopy.status == BookCopyStatus.ON_HOLD)
            .order_by(BookCopy.id.asc())
            .limit(1)
        )
        if copy is not None:
            fulfill_next_reservation_for_copy(db, book_id=reservation.book_id, copy_id=copy.id, now=now)
        renumber_pending_reservations(db, book_id=reservation.book_id)
        expired.append(expired_reservation)

    db.commit()
    return expired
