from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_role
from app.models.user import User, UserRole
from app.schemas.library_setting import LibrarySettingRead, LibraryTimezoneUpdate
from app.services.audit_service import log_admin_action
from app.services.library_setting_service import get_or_create_library_setting, update_library_timezone


router = APIRouter(prefix="/admin/settings", tags=["admin-settings"], dependencies=[Depends(require_role(UserRole.ADMIN))])


@router.get("/timezone", response_model=LibrarySettingRead)
def get_timezone_route(db: Session = Depends(get_db)):
    return get_or_create_library_setting(db)


@router.put("/timezone", response_model=LibrarySettingRead)
def update_timezone_route(
    payload: LibraryTimezoneUpdate,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_role(UserRole.ADMIN)),
):
    setting = update_library_timezone(db, timezone_name=payload.timezone_name)
    log_admin_action(
        db,
        admin_id=admin.id,
        action="LIBRARY_TIMEZONE_UPDATED",
        entity_type="LibrarySetting",
        entity_id=setting.id,
        details={"timezone_name": setting.timezone_name},
    )
    db.commit()
    scheduler = getattr(request.app.state, "scheduler", None)
    if scheduler is not None:
        from app.core.scheduler import reschedule_notifications_job

        reschedule_notifications_job(scheduler, timezone_name=setting.timezone_name)
    return setting
