"""Timezone-aware contact windows for the 24x7 presales scheduler.

The scheduler itself runs around the clock, but *contact* does not:
calling tasks are only scheduled inside the region daytime window
(default 09:00-21:00 Asia/Kolkata) and message channels (WhatsApp /
email / sms) respect quiet hours outside their window (same default).
Both windows and the timezone are configurable per call (and via
``PRESALES_SCHEDULER_*`` env vars); an unknown timezone falls back to
Asia/Kolkata rather than silently using UTC.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TZ = "Asia/Kolkata"
CALL_CHANNELS = ("call", "visit")
MESSAGE_CHANNELS = ("whatsapp", "email", "sms")


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(
        tzinfo=timezone.utc)


@dataclass(frozen=True)
class WindowConfig:
    """Contact windows in one region timezone (hours are local, 0-24)."""

    tz_name: str = DEFAULT_TZ
    call_start_hour: int = 9
    call_end_hour: int = 21
    message_start_hour: int = 9
    message_end_hour: int = 21
    digest_hour: int = 20

    def __post_init__(self) -> None:
        for name in ("call_start_hour", "message_start_hour", "digest_hour"):
            if not 0 <= int(getattr(self, name)) <= 23:
                raise ValueError("%s must be 0-23" % name)
        for name in ("call_end_hour", "message_end_hour"):
            if not 1 <= int(getattr(self, name)) <= 24:
                raise ValueError("%s must be 1-24" % name)
        if self.call_end_hour <= self.call_start_hour:
            raise ValueError("call window end must be after start")
        if self.message_end_hour <= self.message_start_hour:
            raise ValueError("message window end must be after start")

    @property
    def tz(self) -> ZoneInfo:
        try:
            return ZoneInfo(self.tz_name or DEFAULT_TZ)
        except (ZoneInfoNotFoundError, ValueError):
            return ZoneInfo(DEFAULT_TZ)

    @property
    def effective_tz_name(self) -> str:
        return str(self.tz)

    def window_for(self, channel: str) -> tuple:
        if (channel or "").strip().lower() in CALL_CHANNELS:
            return self.call_start_hour, self.call_end_hour
        return self.message_start_hour, self.message_end_hour

    def describe(self) -> dict:
        return {"timezone": self.effective_tz_name,
                "call_window": "%02d:00-%02d:00" % (
                    self.call_start_hour, self.call_end_hour),
                "message_window": "%02d:00-%02d:00" % (
                    self.message_start_hour, self.message_end_hour),
                "quiet_hours": "outside message_window",
                "digest_hour": self.digest_hour}


def config_from_env(base: WindowConfig | None = None) -> WindowConfig:
    """Env overrides: PRESALES_SCHEDULER_TZ / _CALL_START / _CALL_END /
    _MESSAGE_START / _MESSAGE_END / _DIGEST_HOUR. Bad values are ignored
    (the explicit/default config wins), never a crash in the tick."""
    cfg = base or WindowConfig()

    def _int(name: str, fallback: int) -> int:
        try:
            return int(os.environ.get(name, "") or fallback)
        except ValueError:
            return fallback

    try:
        return WindowConfig(
            tz_name=os.environ.get("PRESALES_SCHEDULER_TZ", "").strip()
            or cfg.tz_name,
            call_start_hour=_int("PRESALES_SCHEDULER_CALL_START",
                                 cfg.call_start_hour),
            call_end_hour=_int("PRESALES_SCHEDULER_CALL_END",
                               cfg.call_end_hour),
            message_start_hour=_int("PRESALES_SCHEDULER_MESSAGE_START",
                                    cfg.message_start_hour),
            message_end_hour=_int("PRESALES_SCHEDULER_MESSAGE_END",
                                  cfg.message_end_hour),
            digest_hour=_int("PRESALES_SCHEDULER_DIGEST_HOUR",
                             cfg.digest_hour))
    except ValueError:
        return cfg


def is_allowed(channel: str, moment: datetime,
               config: WindowConfig | None = None) -> bool:
    cfg = config or WindowConfig()
    start, end = cfg.window_for(channel)
    local = _aware(moment).astimezone(cfg.tz)
    return time(start, 0) <= local.time() < time(end % 24, 0) \
        if end < 24 else local.time() >= time(start, 0)


def next_allowed_at(channel: str, moment: datetime,
                    config: WindowConfig | None = None) -> datetime:
    """Earliest instant >= ``moment`` inside the channel's window (UTC)."""
    cfg = config or WindowConfig()
    start, end = cfg.window_for(channel)
    local = _aware(moment).astimezone(cfg.tz)
    if is_allowed(channel, local, cfg):
        return _aware(moment).astimezone(timezone.utc)
    opening = datetime.combine(local.date(), time(start, 0), tzinfo=cfg.tz)
    if local.time() >= time(end % 24, 0) and end < 24:
        opening += timedelta(days=1)
    elif local >= opening:
        opening += timedelta(days=1)
    return opening.astimezone(timezone.utc)
