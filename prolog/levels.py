"""日志级别定义与解析。"""
from __future__ import annotations

import enum
from typing import Union


class Level(enum.IntEnum):
    """日志级别, 数值越小越详细。"""

    TRACE = 5
    DEBUG = 10
    INFO = 20
    SUCCESS = 25
    WARNING = 30
    ERROR = 40
    CRITICAL = 50

    @property
    def name(self) -> str:
        return _LEVEL_NAMES[self.value]

    @classmethod
    def from_name(cls, name: str) -> "Level":
        try:
            return cls[_normalize_key(name)]
        except KeyError as exc:
            raise ValueError(f"未知日志级别: {name!r}") from exc


_LEVEL_NAMES = {
    Level.TRACE: "TRACE",
    Level.DEBUG: "DEBUG",
    Level.INFO: "INFO",
    Level.SUCCESS: "SUCCESS",
    Level.WARNING: "WARNING",
    Level.ERROR: "ERROR",
    Level.CRITICAL: "CRITICAL",
}

_ALIASES = {
    "WARN": "WARNING",
    "FATAL": "CRITICAL",
    "ERR": "ERROR",
    "DBG": "DEBUG",
}


def _normalize_key(name: str) -> str:
    key = str(name).strip().upper()
    return _ALIASES.get(key, key)


def normalize_level(value: Union[str, int, "Level"]) -> Level:
    """把字符串 / 整数 / Level 统一转换为 Level。"""
    if isinstance(value, Level):
        return value
    if isinstance(value, str):
        return Level.from_name(value)
    if isinstance(value, int):
        return Level(value)
    raise TypeError(f"无法解析日志级别: {value!r}")
