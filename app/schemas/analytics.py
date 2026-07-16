from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel

from app.models.book import BookCopyStatus
from app.models.user import MembershipCategory


class TopBookRead(BaseModel):
    book_id: int
    title: str
    author: str
    borrow_count: int


class TopMemberRead(BaseModel):
    member_id: int
    email: str
    borrow_count: int


class GenrePopularityRead(BaseModel):
    genre: str
    borrow_percentage: Decimal


class AvgBorrowDurationRead(BaseModel):
    membership_category: MembershipCategory
    average_days: Decimal


class BookAgingRead(BaseModel):
    book_id: int
    title: str
    author: str
    last_borrowed_at: date | None


class OutstandingFineRead(BaseModel):
    member_id: int
    email: str
    total_unpaid_fines: Decimal


class StockStatusBookRead(BaseModel):
    book_id: int
    title: str
    counts: dict[BookCopyStatus, int]


class StockStatusResponse(BaseModel):
    system_totals: dict[BookCopyStatus, int]
    per_book: list[StockStatusBookRead]
