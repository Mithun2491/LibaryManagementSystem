from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, joinedload

from config import (
    FINE_LIMIT_BEFORE_BLOCKED,
    MEMBERSHIP_RULES,
    STRIKES_BEFORE_SUSPENSION,
    STRIKE_THRESHOLD_DAYS_LATE,
)
from app.core.database import utc_now
from app.core.library_timezone import get_active_library_timezone
from app.core.pagination import PageParams, build_paginated_response
from app.models.book import Book, BookCopy, BookCopyStatus
from app.models.borrow import BorrowRecord
from app.models.holiday import Holiday
from app.models.user import MembershipCategory, User, UserRole
from app.services.audit_service import log_admin_action
from app.services.fine_service import calculate_fine, calculate_late_days
from app.services.reservation_service import fulfill_next_reservation_for_copy, get_active_fulfilled_reservation


def to_library_timezone(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(ZoneInfo(get_active_library_timezone()))


def push_due_date_past_holidays(db: Session, due_at: datetime) -> datetime:
    adjusted_due_at = due_at
    holiday_dates = set(db.scalars(select(Holiday.date)).all())
    while adjusted_due_at.date() in holiday_dates:
        adjusted_due_at += timedelta(days=1)
    return adjusted_due_at


def _get_unpaid_fines_total(db: Session, member_id: int) -> Decimal:
    total = db.scalar(
        select(func.coalesce(func.sum(BorrowRecord.fine_amount), 0))
        .where(BorrowRecord.member_id == member_id, BorrowRecord.fine_paid.is_(False), BorrowRecord.fine_amount > 0)
    )
    return Decimal(total)


def borrow_book(db: Session, *, member: User, book_id: int) -> BorrowRecord:
    if member.role != UserRole.MEMBER:
        raise HTTPException(status_code=403, detail="Only members can borrow books")
    if not member.is_email_verified:
        raise HTTPException(status_code=400, detail="Email must be verified before borrowing")
    if member.is_suspended:
        raise HTTPException(status_code=400, detail="Suspended members cannot borrow books")
    if _get_unpaid_fines_total(db, member.id) >= FINE_LIMIT_BEFORE_BLOCKED:
        raise HTTPException(status_code=400, detail="Unpaid fines must be below ₹100 before borrowing")

    duplicate_active_borrow = db.scalar(
        select(BorrowRecord)
        .join(BookCopy, BorrowRecord.copy_id == BookCopy.id)
        .where(
            BorrowRecord.member_id == member.id,
            BorrowRecord.is_returned.is_(False),
            BookCopy.book_id == book_id,
        )
    )
    if duplicate_active_borrow:
        raise HTTPException(status_code=400, detail="You already have an active borrow for this book")

    active_borrow_count = db.scalar(
        select(func.count(BorrowRecord.id)).where(BorrowRecord.member_id == member.id, BorrowRecord.is_returned.is_(False))
    )
    membership_rules = MEMBERSHIP_RULES[member.membership_category.value]
    if active_borrow_count >= membership_rules["max_books"]:
        raise HTTPException(status_code=400, detail="Borrowing limit reached for your membership category")

    try:
        fulfilled_reservation = get_active_fulfilled_reservation(db, member_id=member.id, book_id=book_id)
        target_status = BookCopyStatus.ON_HOLD if fulfilled_reservation else BookCopyStatus.AVAILABLE
        available_copy = db.scalar(
            select(BookCopy.id)
            .where(BookCopy.book_id == book_id, BookCopy.status == target_status)
            .order_by(BookCopy.id)
            .limit(1)
        )
        if available_copy is None:
            raise HTTPException(status_code=409, detail="No available copies for this book")

        borrowed_at = utc_now()
        due_at = push_due_date_past_holidays(db, borrowed_at + timedelta(days=membership_rules["loan_days"]))
        result = db.execute(
            update(BookCopy)
            .where(BookCopy.id == available_copy, BookCopy.status == target_status)
            .values(status=BookCopyStatus.BORROWED)
        )
        if result.rowcount == 0:
            db.rollback()
            raise HTTPException(status_code=409, detail="Copy no longer available")

        borrow = BorrowRecord(
            member_id=member.id,
            copy_id=available_copy,
            borrowed_at=borrowed_at,
            due_at=due_at,
            fine_amount=Decimal("0"),
        )
        db.add(borrow)
        db.commit()
        db.refresh(borrow)
        return borrow
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        raise


def return_book(db: Session, *, member: User, borrow_id: int) -> tuple[str, BorrowRecord]:
    borrow = db.scalar(
        select(BorrowRecord)
        .options(joinedload(BorrowRecord.copy))
        .where(BorrowRecord.id == borrow_id, BorrowRecord.member_id == member.id)
    )
    if not borrow:
        raise HTTPException(status_code=404, detail="Borrow record not found for this member")
    if borrow.is_returned:
        return "Borrow record already returned", borrow

    returned_at = utc_now()
    membership_category = member.membership_category
    days_late = calculate_late_days(borrow.due_at, returned_at)
    fine = calculate_fine(membership_category, days_late)

    borrow.returned_at = returned_at
    borrow.is_returned = True
    borrow.fine_amount = fine
    borrow.copy.status = BookCopyStatus.AVAILABLE

    if days_late > STRIKE_THRESHOLD_DAYS_LATE:
        member.strike_count += 1
        if member.strike_count >= STRIKES_BEFORE_SUSPENSION and not member.is_suspended:
            member.is_suspended = True
            log_admin_action(
                db,
                admin_id=member.id,
                action="MEMBER_SUSPENDED",
                entity_type="User",
                entity_id=member.id,
                details={"reason": "Automatic suspension after late-return strikes"},
            )

    fulfill_next_reservation_for_copy(db, book_id=borrow.copy.book_id, copy_id=borrow.copy.id, now=returned_at)

    db.commit()

    db.refresh(borrow)
    return "Book returned successfully", borrow


def pay_fine(db: Session, *, member: User, borrow_id: int) -> tuple[str, BorrowRecord]:
    borrow = db.scalar(select(BorrowRecord).where(BorrowRecord.id == borrow_id, BorrowRecord.member_id == member.id))
    if not borrow:
        raise HTTPException(status_code=404, detail="Borrow record not found for this member")
    if borrow.fine_paid:
        return "Fine already paid", borrow

    borrow.fine_paid = True
    db.commit()

    db.refresh(borrow)
    return "Fine paid successfully", borrow


def list_member_fines(db: Session, *, member_id: int, params: PageParams, paid: bool | None = None):
    query = select(BorrowRecord).where(BorrowRecord.member_id == member_id, BorrowRecord.fine_amount >= 0)
    if paid is not None:
        query = query.where(BorrowRecord.fine_paid.is_(paid))

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(
        query.order_by(BorrowRecord.id.desc()).offset((params.page - 1) * params.page_size).limit(params.page_size)
    ).all()
    return build_paginated_response(items=items, total=total, params=params)


def list_member_borrow_history(db: Session, *, member_id: int, params: PageParams):
    query = select(BorrowRecord).where(BorrowRecord.member_id == member_id)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(
        query.order_by(BorrowRecord.borrowed_at.desc(), BorrowRecord.id.desc())
        .offset((params.page - 1) * params.page_size)
        .limit(params.page_size)
    ).all()
    return build_paginated_response(items=items, total=total, params=params)
