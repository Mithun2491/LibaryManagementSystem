from __future__ import annotations

from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app.core.database import SessionLocal
from app.core.library_timezone import get_active_library_timezone
from app.jobs.notification_job import run_daily_notifications


def _scheduled_notifications_job() -> None:
    db = SessionLocal()
    try:
        run_daily_notifications(db)
    finally:
        db.close()


def create_scheduler() -> BackgroundScheduler:
    timezone = ZoneInfo(get_active_library_timezone())
    scheduler = BackgroundScheduler(timezone=timezone)
    scheduler.add_job(_scheduled_notifications_job, CronTrigger(hour=9, minute=0, timezone=timezone), id="daily_notifications")
    return scheduler


def reschedule_notifications_job(scheduler: BackgroundScheduler, *, timezone_name: str) -> None:
    timezone = ZoneInfo(timezone_name)
    scheduler.reschedule_job("daily_notifications", trigger=CronTrigger(hour=9, minute=0, timezone=timezone))
