from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_role
from app.core.pagination import PageParams, PaginatedResponse, pagination_params
from app.models.user import User, UserRole
from app.schemas.borrow import BorrowActionResponse, BorrowRead, FinePaymentResponse
from app.services.borrow_service import borrow_book, list_member_borrow_history, list_member_fines, pay_fine, return_book


router = APIRouter(tags=["borrow"], dependencies=[Depends(require_role(UserRole.MEMBER))])


@router.post("/borrow/{book_id}", response_model=BorrowRead)
def borrow_route(book_id: int, db: Session = Depends(get_db), member: User = Depends(require_role(UserRole.MEMBER))):
    return borrow_book(db, member=member, book_id=book_id)


@router.post("/return/{borrow_id}", response_model=BorrowActionResponse)
def return_route(borrow_id: int, db: Session = Depends(get_db), member: User = Depends(require_role(UserRole.MEMBER))):
    message, borrow = return_book(db, member=member, borrow_id=borrow_id)
    return {"message": message, "borrow": borrow}


@router.post("/fines/{borrow_id}/pay", response_model=FinePaymentResponse)
def pay_fine_route(borrow_id: int, db: Session = Depends(get_db), member: User = Depends(require_role(UserRole.MEMBER))):
    message, borrow = pay_fine(db, member=member, borrow_id=borrow_id)
    return {"message": message, "borrow": borrow}


@router.get("/fines/me", response_model=PaginatedResponse[BorrowRead])
def fines_me_route(
    paid: bool | None = None,
    params: PageParams = Depends(pagination_params),
    db: Session = Depends(get_db),
    member: User = Depends(require_role(UserRole.MEMBER)),
):
    return list_member_fines(db, member_id=member.id, params=params, paid=paid)


@router.get("/borrows/me", response_model=PaginatedResponse[BorrowRead])
def borrow_history_route(
    params: PageParams = Depends(pagination_params),
    db: Session = Depends(get_db),
    member: User = Depends(require_role(UserRole.MEMBER)),
):
    return list_member_borrow_history(db, member_id=member.id, params=params)
