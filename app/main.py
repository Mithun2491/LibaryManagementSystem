from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.exc import SQLAlchemyError

from config import LIBRARY_TIMEZONE
from app.core.database import SessionLocal
from app.core.library_timezone import set_active_library_timezone
from app.core.scheduler import create_scheduler
from app.routers.settings import router as settings_router
from app.services.library_setting_service import sync_library_timezone
from app.routers.analytics import router as analytics_router
from app.routers.auth import router as auth_router
from app.routers.books import admin_router as admin_books_router
from app.routers.books import router as books_router
from app.routers.borrow import router as borrow_router
from app.routers.holidays import admin_router as admin_holidays_router
from app.routers.holidays import router as holidays_router
from app.routers.notifications import router as notifications_router
from app.routers.recommendations import router as recommendations_router
from app.routers.reservations import admin_router as admin_reservations_router
from app.routers.reservations import router as reservations_router
from app.routers.users import router as users_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    db = SessionLocal()
    try:
        try:
            sync_library_timezone(db)
        except SQLAlchemyError:
            set_active_library_timezone(LIBRARY_TIMEZONE)
    finally:
        db.close()
    scheduler = create_scheduler()
    scheduler.start()
    app.state.scheduler = scheduler
    try:
        yield
    finally:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Library Management System", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(analytics_router)
app.include_router(admin_books_router)
app.include_router(admin_holidays_router)
app.include_router(admin_reservations_router)
app.include_router(settings_router)
app.include_router(books_router)
app.include_router(borrow_router)
app.include_router(holidays_router)
app.include_router(reservations_router)
app.include_router(recommendations_router)
app.include_router(notifications_router)
