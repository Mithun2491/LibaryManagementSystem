from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_role
from app.core.pagination import PageParams, PaginatedResponse, pagination_params
from app.models.notification import NotificationType
from app.models.user import User, UserRole
from app.schemas.notification import NotificationRead
from app.services.notification_service import list_member_notifications, mark_notification_read


router = APIRouter(tags=["notifications"], dependencies=[Depends(require_role(UserRole.MEMBER))])


@router.get("/notifications/me", response_model=PaginatedResponse[NotificationRead])
def notifications_me_route(
    read: bool | None = None,
    type: NotificationType | None = None,
    params: PageParams = Depends(pagination_params),
    db: Session = Depends(get_db),
    member: User = Depends(require_role(UserRole.MEMBER)),
):
    return list_member_notifications(db, member_id=member.id, params=params, read=read, notification_type=type)


@router.patch("/notifications/{notification_id}/read", response_model=NotificationRead)
def mark_notification_read_route(
    notification_id: int,
    db: Session = Depends(get_db),
    member: User = Depends(require_role(UserRole.MEMBER)),
):
    return mark_notification_read(db, member_id=member.id, notification_id=notification_id)
