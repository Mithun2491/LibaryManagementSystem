from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class LibraryTimezoneUpdate(BaseModel):
    timezone_name: str


class LibrarySettingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    timezone_name: str
