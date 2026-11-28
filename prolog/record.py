"""日志记录数据结构。"""
from __future__ import annotations

import socket
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from prolog.levels import Level

_HOSTNAME = socket.gethostname()
_PROCESS_ID = __import__("os").getpid()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class LogRecord:
    """一条完整的日志快照。"""

    level: Level
    message: str
    logger_name: str
    timestamp: datetime = field(default_factory=_utc_now)
    extra: Dict[str, Any] = field(default_factory=dict)
    exc_info: Optional[str] = None
    thread_name: str = field(default_factory=lambda: threading.current_thread().name)
    thread_id: int = field(default_factory=lambda: threading.get_ident())
    process_id: int = _PROCESS_ID
    hostname: str = _HOSTNAME
    record_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    # -- 派生属性 ---------------------------------------------------------
    @property
    def epoch_ms(self) -> int:
        return int(self.timestamp.timestamp() * 1000)

    @property
    def level_name(self) -> str:
        return self.level.name

    @property
    def local_time(self) -> str:
        return self.timestamp.astimezone().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

    @property
    def iso_time(self) -> str:
        return self.timestamp.isoformat()

    def to_dict(self) -> Dict[str, Any]:
        """转换为可 JSON 序列化的普通字典。"""
        return {
            "id": self.record_id,
            "time": self.iso_time,
            "level": self.level_name,
            "logger": self.logger_name,
            "message": self.message,
            "thread": self.thread_name,
            "thread_id": self.thread_id,
            "process": self.process_id,
            "host": self.hostname,
            "extra": self.extra,
            "exc_info": self.exc_info,
        }

    @classmethod
    def capture_exception(cls, level: Level, message: str, logger_name: str,
                          exc: BaseException, **extra: Any) -> "LogRecord":
        from prolog.levels import Level as _L  # noqa: 避免循环
        tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        return cls(
            level=level,
            message=message,
            logger_name=logger_name,
            exc_info=tb,
            extra={"exception_type": type(exc).__name__, **extra},
        )


__all__ = ["LogRecord", "Level", "_utc_now", "time"]
