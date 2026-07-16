from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_role
from app.models.user import UserRole
from app.schemas.analytics import (
    AvgBorrowDurationRead,
    BookAgingRead,
    GenrePopularityRead,
    OutstandingFineRead,
    StockStatusResponse,
    TopBookRead,
    TopMemberRead,
)
from app.services.analytics_service import (
    aging_books,
    average_borrow_duration_by_membership,
    genre_popularity_last_30_days,
    outstanding_fines_by_member,
    stock_status,
    top_books_last_30_days,
    top_members_last_30_days,
)


router = APIRouter(prefix="/analytics", tags=["analytics"], dependencies=[Depends(require_role(UserRole.ADMIN))])


@router.get("/top-books", response_model=list[TopBookRead])
def top_books_route(db: Session = Depends(get_db)):
    return top_books_last_30_days(db)


@router.get("/top-members", response_model=list[TopMemberRead])
def top_members_route(db: Session = Depends(get_db)):
    return top_members_last_30_days(db)


@router.get("/genre-popularity", response_model=list[GenrePopularityRead])
def genre_popularity_route(db: Session = Depends(get_db)):
    return genre_popularity_last_30_days(db)


@router.get("/avg-borrow-duration", response_model=list[AvgBorrowDurationRead])
def avg_borrow_duration_route(db: Session = Depends(get_db)):
    return average_borrow_duration_by_membership(db)


@router.get("/book-aging", response_model=list[BookAgingRead])
def book_aging_route(db: Session = Depends(get_db)):
    return aging_books(db)


@router.get("/outstanding-fines", response_model=list[OutstandingFineRead])
def outstanding_fines_route(db: Session = Depends(get_db)):
    return outstanding_fines_by_member(db)


@router.get("/stock-status", response_model=StockStatusResponse)
def stock_status_route(db: Session = Depends(get_db)):
    return stock_status(db)
