from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict


class HolidayCreate(BaseModel):
    date: date
    description: str


class HolidayRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    date: date
    description: str
