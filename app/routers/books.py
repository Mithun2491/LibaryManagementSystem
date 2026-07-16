from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_role
from app.core.pagination import PageParams, PaginatedResponse, pagination_params
from app.models.book import Book, BookCondition, BookCopy
from app.models.user import User, UserRole
from app.schemas.book import BookCreate, BookDetailRead, BookListRead, BookUpdate, CopyConditionUpdate
from app.services.book_service import create_book, get_book_detail, list_books, soft_delete_book, update_book, update_copy_condition


router = APIRouter(tags=["books"])
admin_router = APIRouter(prefix="/admin", tags=["admin-books"], dependencies=[Depends(require_role(UserRole.ADMIN))])


@admin_router.post("/books", response_model=BookDetailRead, status_code=201)
def create_book_route(payload: BookCreate, db: Session = Depends(get_db), admin: User = Depends(require_role(UserRole.ADMIN))):
    return create_book(db, payload=payload, admin_id=admin.id)


@admin_router.put("/books/{book_id}", response_model=BookDetailRead)
def update_book_route(book_id: int, payload: BookUpdate, db: Session = Depends(get_db), admin: User = Depends(require_role(UserRole.ADMIN))):
    book = db.get(Book, book_id)
    if not book or book.is_deleted:
        raise HTTPException(status_code=404, detail="Book not found")
    return update_book(db, book=book, payload=payload, admin_id=admin.id)


@admin_router.delete("/books/{book_id}")
def delete_book_route(book_id: int, db: Session = Depends(get_db), admin: User = Depends(require_role(UserRole.ADMIN))):
    book = db.get(Book, book_id)
    if not book or book.is_deleted:
        raise HTTPException(status_code=404, detail="Book not found")
    soft_delete_book(db, book=book, admin_id=admin.id)
    return {"message": "Book soft-deleted successfully"}


@admin_router.patch("/copies/{copy_id}/condition")
def update_copy_condition_route(
    copy_id: int,
    payload: CopyConditionUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_role(UserRole.ADMIN)),
):
    copy = db.get(BookCopy, copy_id)
    if not copy:
        raise HTTPException(status_code=404, detail="Copy not found")
    return update_copy_condition(db, copy=copy, new_condition=payload.condition, admin_id=admin.id)


@router.get("/books", response_model=PaginatedResponse[BookListRead], dependencies=[Depends(require_role(UserRole.MEMBER))])
def list_books_route(
    genre: str | None = None,
    author: str | None = None,
    condition: BookCondition | None = None,
    available_only: bool = False,
    params: PageParams = Depends(pagination_params),
    db: Session = Depends(get_db),
):
    return list_books(
        db,
        params=params,
        genre=genre,
        author=author,
        condition=condition,
        available_only=available_only,
    )


@router.get("/books/{book_id}", response_model=BookDetailRead, dependencies=[Depends(require_role(UserRole.MEMBER))])
def get_book_detail_route(book_id: int, db: Session = Depends(get_db)):
    book = get_book_detail(db, book_id=book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")
    return book
