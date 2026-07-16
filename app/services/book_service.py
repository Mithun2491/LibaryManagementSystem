from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.pagination import PageParams, build_paginated_response
from app.core.database import utc_now
from app.models.book import Book, BookCondition, BookCopy, BookCopyStatus, ConditionHistory, Genre
from app.models.reservation import Reservation, ReservationStatus
from app.services.audit_service import log_admin_action


def get_or_create_genres(db: Session, genre_names: list[str]) -> list[Genre]:
    normalized_names = [name.strip() for name in genre_names if name.strip()]
    existing = db.scalars(select(Genre).where(Genre.name.in_(normalized_names))).all() if normalized_names else []
    existing_map = {genre.name: genre for genre in existing}
    genres = []
    for name in normalized_names:
        genre = existing_map.get(name)
        if genre is None:
            genre = Genre(name=name)
            db.add(genre)
            db.flush()
        genres.append(genre)
    return genres


def create_book(db: Session, *, payload, admin_id: int) -> Book:
    book = Book(
        title=payload.title,
        author=payload.author,
        isbn=payload.isbn,
        publication_year=payload.publication_year,
    )
    book.genres = get_or_create_genres(db, payload.genres)
    db.add(book)
    db.flush()

    for copy_group in payload.copies:
        for _ in range(copy_group.count):
            status = BookCopyStatus.DAMAGED if copy_group.condition == BookCondition.DAMAGED else BookCopyStatus.AVAILABLE
            db.add(BookCopy(book_id=book.id, condition=copy_group.condition, status=status))

    db.flush()
    log_admin_action(
        db,
        admin_id=admin_id,
        action="BOOK_CREATED",
        entity_type="Book",
        entity_id=book.id,
        details={"title": book.title, "copy_count": sum(group.count for group in payload.copies)},
    )
    db.commit()
    return db.scalar(select(Book).options(selectinload(Book.genres), selectinload(Book.copies)).where(Book.id == book.id))


def update_book(db: Session, *, book: Book, payload, admin_id: int) -> Book:
    changed_fields = {}
    for field in ("title", "author", "isbn", "publication_year"):
        new_value = getattr(payload, field)
        if new_value is not None and new_value != getattr(book, field):
            changed_fields[field] = {"old": getattr(book, field), "new": new_value}
            setattr(book, field, new_value)

    if payload.genres is not None:
        old_genres = sorted([genre.name for genre in book.genres])
        new_genres = sorted([genre.name for genre in get_or_create_genres(db, payload.genres)])
        if old_genres != new_genres:
            changed_fields["genres"] = {"old": old_genres, "new": new_genres}
            book.genres = get_or_create_genres(db, payload.genres)

    log_admin_action(
        db,
        admin_id=admin_id,
        action="BOOK_UPDATED",
        entity_type="Book",
        entity_id=book.id,
        details=changed_fields,
    )
    db.commit()
    return db.scalar(select(Book).options(selectinload(Book.genres), selectinload(Book.copies)).where(Book.id == book.id))


def soft_delete_book(db: Session, *, book: Book, admin_id: int) -> None:
    borrowed_copy = db.scalar(select(BookCopy).where(BookCopy.book_id == book.id, BookCopy.status == BookCopyStatus.BORROWED))
    if borrowed_copy:
        from fastapi import HTTPException

        raise HTTPException(status_code=409, detail="Cannot delete a book while one of its copies is currently borrowed")

    reservation = db.scalar(
        select(Reservation).where(
            Reservation.book_id == book.id,
            Reservation.status.in_([ReservationStatus.PENDING, ReservationStatus.FULFILLED]),
        )
    )
    if reservation:
        from fastapi import HTTPException

        raise HTTPException(status_code=409, detail="Cannot delete a book with pending or fulfilled reservations")

    book.is_deleted = True
    book.deleted_at = utc_now()
    log_admin_action(
        db,
        admin_id=admin_id,
        action="BOOK_DELETED",
        entity_type="Book",
        entity_id=book.id,
        details={"deleted_at": book.deleted_at.isoformat()},
    )
    db.commit()


def list_books(
    db: Session,
    *,
    params: PageParams,
    genre: str | None = None,
    author: str | None = None,
    condition: BookCondition | None = None,
    available_only: bool = False,
):
    query = select(Book.id).where(Book.is_deleted.is_(False))
    if genre is not None:
        query = query.join(Book.genres).where(Genre.name == genre)
    if author is not None:
        query = query.where(Book.author == author)
    if condition is not None or available_only:
        query = query.join(Book.copies)
    if condition is not None:
        query = query.where(BookCopy.condition == condition)
    if available_only:
        query = query.where(BookCopy.status == BookCopyStatus.AVAILABLE)

    query = query.distinct()
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    book_ids = db.scalars(
        query.order_by(Book.id).offset((params.page - 1) * params.page_size).limit(params.page_size)
    ).all()

    books = []
    if book_ids:
        books = db.scalars(
            select(Book).options(selectinload(Book.genres)).where(Book.id.in_(book_ids)).order_by(Book.id)
        ).all()

    counts = {}
    if book_ids:
        rows = db.execute(
            select(BookCopy.book_id, func.count(BookCopy.id))
            .where(BookCopy.book_id.in_(book_ids), BookCopy.status == BookCopyStatus.AVAILABLE)
            .group_by(BookCopy.book_id)
        ).all()
        counts = {book_id: count for book_id, count in rows}

    items = [
        {
            "id": book.id,
            "title": book.title,
            "author": book.author,
            "isbn": book.isbn,
            "publication_year": book.publication_year,
            "available_copy_count": counts.get(book.id, 0),
            "genres": book.genres,
        }
        for book in books
    ]
    return build_paginated_response(items=items, total=total, params=params)


def get_book_detail(db: Session, *, book_id: int) -> Book | None:
    return db.scalar(
        select(Book).options(selectinload(Book.genres), selectinload(Book.copies)).where(Book.id == book_id, Book.is_deleted.is_(False))
    )


def update_copy_condition(db: Session, *, copy: BookCopy, new_condition: BookCondition, admin_id: int) -> BookCopy:
    old_condition = copy.condition
    copy.condition = new_condition
    if new_condition == BookCondition.DAMAGED:
        copy.status = BookCopyStatus.DAMAGED
    elif copy.status != BookCopyStatus.BORROWED:
        copy.status = BookCopyStatus.AVAILABLE

    history = ConditionHistory(
        copy_id=copy.id,
        old_condition=old_condition,
        new_condition=new_condition,
        changed_by_admin_id=admin_id,
        changed_at=utc_now(),
    )
    db.add(history)
    log_admin_action(
        db,
        admin_id=admin_id,
        action="CONDITION_UPDATED",
        entity_type="BookCopy",
        entity_id=copy.id,
        details={"old_condition": old_condition.value, "new_condition": new_condition.value},
    )
    db.commit()
    db.refresh(copy)
    return copy
