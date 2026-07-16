from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_role
from app.core.pagination import PageParams, PaginatedResponse, pagination_params
from app.models.user import User, UserRole
from app.models.reservation import ReservationStatus
from app.schemas.reservation import ReservationRead
from app.services.reservation_service import cancel_reservation, create_reservation, list_member_reservations, process_expired_reservations


router = APIRouter(tags=["reservations"], dependencies=[Depends(require_role(UserRole.MEMBER))])
admin_router = APIRouter(prefix="/admin", tags=["admin-reservations"], dependencies=[Depends(require_role(UserRole.ADMIN))])


@router.post("/reservations/{book_id}", response_model=ReservationRead, status_code=201)
def create_reservation_route(book_id: int, db: Session = Depends(get_db), member: User = Depends(require_role(UserRole.MEMBER))):
    return create_reservation(db, member=member, book_id=book_id)


@router.delete("/reservations/{reservation_id}", response_model=ReservationRead)
def cancel_reservation_route(
    reservation_id: int,
    db: Session = Depends(get_db),
    member: User = Depends(require_role(UserRole.MEMBER)),
):
    return cancel_reservation(db, member=member, reservation_id=reservation_id)


@router.get("/reservations/me", response_model=PaginatedResponse[ReservationRead])
def reservations_me_route(
    status: ReservationStatus | None = None,
    params: PageParams = Depends(pagination_params),
    db: Session = Depends(get_db),
    member: User = Depends(require_role(UserRole.MEMBER)),
):
    return list_member_reservations(db, member_id=member.id, params=params, status=status)


@admin_router.post("/reservations/process-expired", response_model=list[ReservationRead])
def process_expired_reservations_route(db: Session = Depends(get_db)):
    return process_expired_reservations(db)
