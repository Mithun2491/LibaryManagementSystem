from __future__ import annotations

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class LibrarySetting(Base):
    __tablename__ = "library_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    timezone_name: Mapped[str] = mapped_column(String(100), nullable=False)
