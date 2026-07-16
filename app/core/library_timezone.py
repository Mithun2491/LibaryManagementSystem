from __future__ import annotations

from threading import Lock
from zoneinfo import ZoneInfo

from config import LIBRARY_TIMEZONE


_timezone_name = LIBRARY_TIMEZONE
_lock = Lock()


def get_active_library_timezone() -> str:
    with _lock:
        return _timezone_name


def set_active_library_timezone(timezone_name: str) -> None:
    ZoneInfo(timezone_name)
    with _lock:
        global _timezone_name
        _timezone_name = timezone_name
