from __future__ import annotations

from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from dateutil.relativedelta import relativedelta
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.models.book import Book, BookCopy, BookCopyStatus, Genre, book_genres
from app.models.borrow import BorrowRecord
from app.models.user import User


def top_books_last_30_days(db: Session) -> list[dict]:
    since = utc_now() - timedelta(days=30)
    rows = db.execute(
        select(
            Book.id.label("book_id"),
            Book.title,
            Book.author,
            func.count(BorrowRecord.id).label("borrow_count"),
        )
        .join(BookCopy, BookCopy.book_id == Book.id)
        .join(BorrowRecord, BorrowRecord.copy_id == BookCopy.id)
        .where(BorrowRecord.borrowed_at >= since, Book.is_deleted.is_(False))
        .group_by(Book.id, Book.title, Book.author)
        .order_by(func.count(BorrowRecord.id).desc(), Book.id.asc())
        .limit(10)
    ).all()
    return [dict(row._mapping) for row in rows]


def top_members_last_30_days(db: Session) -> list[dict]:
    since = utc_now() - timedelta(days=30)
    rows = db.execute(
        select(
            User.id.label("member_id"),
            User.email,
            func.count(BorrowRecord.id).label("borrow_count"),
        )
        .join(BorrowRecord, BorrowRecord.member_id == User.id)
        .where(BorrowRecord.borrowed_at >= since, User.is_deleted.is_(False))
        .group_by(User.id, User.email)
        .order_by(func.count(BorrowRecord.id).desc(), User.id.asc())
        .limit(10)
    ).all()
    return [dict(row._mapping) for row in rows]


def genre_popularity_last_30_days(db: Session) -> list[dict]:
    since = utc_now() - timedelta(days=30)
    rows = db.execute(
        select(
            Genre.name.label("genre"),
            func.count(BorrowRecord.id).label("borrow_count"),
        )
        .join(book_genres, book_genres.c.genre_id == Genre.id)
        .join(Book, Book.id == book_genres.c.book_id)
        .join(BookCopy, BookCopy.book_id == Book.id)
        .join(BorrowRecord, BorrowRecord.copy_id == BookCopy.id)
        .where(BorrowRecord.borrowed_at >= since, Book.is_deleted.is_(False))
        .group_by(Genre.name)
        .order_by(Genre.name.asc())
    ).all()
    total = sum(row.borrow_count for row in rows)
    if total == 0:
        return []
    return [
        {
            "genre": row.genre,
            "borrow_percentage": (Decimal(row.borrow_count) * Decimal("100") / Decimal(total)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            ),
        }
        for row in rows
    ]


def average_borrow_duration_by_membership(db: Session) -> list[dict]:
    duration_days = (func.julianday(BorrowRecord.returned_at) - func.julianday(BorrowRecord.borrowed_at))
    rows = db.execute(
        select(
            User.membership_category,
            func.avg(duration_days).label("average_days"),
        )
        .join(BorrowRecord, BorrowRecord.member_id == User.id)
        .where(
            BorrowRecord.is_returned.is_(True),
            BorrowRecord.returned_at.is_not(None),
            User.membership_category.is_not(None),
        )
        .group_by(User.membership_category)
        .order_by(User.membership_category.asc())
    ).all()
    return [
        {
            "membership_category": row.membership_category,
            "average_days": Decimal(str(row.average_days)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        }
        for row in rows
    ]


def aging_books(db: Session) -> list[dict]:
    threshold = utc_now() - relativedelta(months=6)
    last_borrow_subquery = (
        select(
            BookCopy.book_id.label("book_id"),
            func.max(BorrowRecord.borrowed_at).label("last_borrowed_at"),
        )
        .join(BorrowRecord, BorrowRecord.copy_id == BookCopy.id)
        .group_by(BookCopy.book_id)
        .subquery()
    )
    rows = db.execute(
        select(
            Book.id.label("book_id"),
            Book.title,
            Book.author,
            last_borrow_subquery.c.last_borrowed_at,
        )
        .outerjoin(last_borrow_subquery, last_borrow_subquery.c.book_id == Book.id)
        .where(
            Book.is_deleted.is_(False),
            (last_borrow_subquery.c.last_borrowed_at.is_(None)) | (last_borrow_subquery.c.last_borrowed_at < threshold),
        )
        .order_by(Book.id.asc())
    ).all()
    return [
        {
            "book_id": row.book_id,
            "title": row.title,
            "author": row.author,
            "last_borrowed_at": row.last_borrowed_at.date() if row.last_borrowed_at else None,
        }
        for row in rows
    ]


def outstanding_fines_by_member(db: Session) -> list[dict]:
    rows = db.execute(
        select(
            User.id.label("member_id"),
            User.email,
            func.coalesce(func.sum(BorrowRecord.fine_amount), 0).label("total_unpaid_fines"),
        )
        .join(BorrowRecord, BorrowRecord.member_id == User.id)
        .where(
            BorrowRecord.fine_paid.is_(False),
            BorrowRecord.fine_amount > 0,
            User.is_deleted.is_(False),
        )
        .group_by(User.id, User.email)
        .order_by(func.sum(BorrowRecord.fine_amount).desc(), User.id.asc())
    ).all()
    return [
        {
            "member_id": row.member_id,
            "email": row.email,
            "total_unpaid_fines": Decimal(row.total_unpaid_fines).quantize(Decimal("0.01")),
        }
        for row in rows
    ]


def stock_status(db: Session) -> dict:
    status_cases = {
        status: func.sum(case((BookCopy.status == status, 1), else_=0)).label(status.value.lower())
        for status in BookCopyStatus
    }
    rows = db.execute(
        select(
            Book.id.label("book_id"),
            Book.title,
            *status_cases.values(),
        )
        .join(BookCopy, BookCopy.book_id == Book.id)
        .where(Book.is_deleted.is_(False))
        .group_by(Book.id, Book.title)
        .order_by(Book.id.asc())
    ).all()

    per_book = []
    system_totals = {status: 0 for status in BookCopyStatus}
    for row in rows:
        counts = {status: int(getattr(row, status.value.lower()) or 0) for status in BookCopyStatus}
        for status, value in counts.items():
            system_totals[status] += value
        per_book.append({"book_id": row.book_id, "title": row.title, "counts": counts})

    return {"system_totals": system_totals, "per_book": per_book}
