from __future__ import annotations

from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from config import LIBRARY_TIMEZONE
from app.core.library_timezone import set_active_library_timezone
from app.models.library_setting import LibrarySetting


def get_or_create_library_setting(db: Session) -> LibrarySetting:
    setting = db.scalar(select(LibrarySetting).where(LibrarySetting.id == 1))
    if setting is None:
        setting = LibrarySetting(id=1, timezone_name=LIBRARY_TIMEZONE)
        db.add(setting)
        db.commit()
        db.refresh(setting)
    return setting


def sync_library_timezone(db: Session) -> str:
    setting = get_or_create_library_setting(db)
    set_active_library_timezone(setting.timezone_name)
    return setting.timezone_name


def update_library_timezone(db: Session, *, timezone_name: str) -> LibrarySetting:
    ZoneInfo(timezone_name)
    setting = get_or_create_library_setting(db)
    setting.timezone_name = timezone_name
    db.commit()
    db.refresh(setting)
    set_active_library_timezone(setting.timezone_name)
    return setting
