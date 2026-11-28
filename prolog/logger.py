from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Any, Dict, Iterator, Optional

from prolog.handlers import Handler
from prolog.levels import Level, normalize_level
from prolog.record import LogRecord


class Logger:
    """具名日志记录器。"""

    def __init__(self, name: str, level: Optional[object] = None,
                 parent: Optional["Logger"] = None,
                 bound: Optional[Dict[str, Any]] = None):
        self.name = name
        self._explicit_level: Optional[Level] = (
            normalize_level(level) if level is not None else None)
        self.parent = parent
        self.handlers: list[Handler] = []
        self.propagate = True
        self._bound: Dict[str, Any] = dict(bound or {})

    # -- 级别 -------------------------------------------------------------
    @property
    def level(self) -> Level:
        if self._explicit_level is not None:
            return self._explicit_level
        if self.parent is not None:
            return self.parent.level
        return Level.INFO

    def set_level(self, level: object) -> "Logger":
        self._explicit_level = normalize_level(level)
        return self

    def is_enabled_for(self, level: object) -> bool:
        return normalize_level(level) >= self.level

    # -- 上下文绑定 -------------------------------------------------------
    def bind(self, **kwargs: Any) -> "Logger":
        """返回一个附带固定上下文字段的新 Logger (子记录器)。"""
        child = Logger(self.name, parent=self.parent, bound={**self._bound, **kwargs})
        child.handlers = self.handlers
        child.propagate = self.propagate
        child._explicit_level = self._explicit_level
        child._bound_parent = self  # 供 propagate 链找到本层绑定
        return child

    # -- 处理器 -----------------------------------------------------------
    def add_handler(self, handler: Handler) -> "Logger":
        self.handlers.append(handler)
        return self

    def remove_handler(self, handler: Handler) -> "Logger":
        if handler in self.handlers:
            self.handlers.remove(handler)
        return self

    def clear_handlers(self) -> "Logger":
        self.handlers.clear()
        return self

    # -- 核心记录 ---------------------------------------------------------
    def log(self, level: object, message: str, *args: Any, **kwargs: Any) -> None:
        lvl = normalize_level(level)
        if not self.is_enabled_for(lvl):
            return
        if args:
            try:
                message = message.format(*args)
            except Exception:
                pass
        exc = kwargs.pop("exc", None)
        extra = {**self._bound}
        if kwargs:
            extra.update(kwargs)
        if exc is not None:
            record = LogRecord.capture_exception(lvl, message, self.name, exc, **extra)
        else:
            record = LogRecord(level=lvl, message=message,
                               logger_name=self.name, extra=extra)
        self._dispatch(record)

    def _dispatch(self, record: LogRecord) -> None:
        seen = set()
        node: Optional[Logger] = self
        while node is not None and id(node) not in seen:
            seen.add(id(node))
            for handler in node.handlers:
                handler.handle(record)
            if not node.propagate:
                break
            node = node.parent

    # -- 快捷方法 ---------------------------------------------------------
    def trace(self, msg: str, *a: Any, **kw: Any) -> None:
        self.log(Level.TRACE, msg, *a, **kw)

    def debug(self, msg: str, *a: Any, **kw: Any) -> None:
        self.log(Level.DEBUG, msg, *a, **kw)

    def info(self, msg: str, *a: Any, **kw: Any) -> None:
        self.log(Level.INFO, msg, *a, **kw)

    def success(self, msg: str, *a: Any, **kw: Any) -> None:
        self.log(Level.SUCCESS, msg, *a, **kw)

    def warning(self, msg: str, *a: Any, **kw: Any) -> None:
        self.log(Level.WARNING, msg, *a, **kw)

    def error(self, msg: str, *a: Any, **kw: Any) -> None:
        self.log(Level.ERROR, msg, *a, **kw)

    def critical(self, msg: str, *a: Any, **kw: Any) -> None:
        self.log(Level.CRITICAL, msg, *a, **kw)

    def exception(self, msg: str, exc: BaseException, **kw: Any) -> None:
        self.log(Level.ERROR, msg, exc=exc, **kw)

    # -- 计时器 -----------------------------------------------------------
    @contextmanager
    def timer(self, message: str, level: object = Level.INFO, **kw: Any) -> Iterator[None]:
        start = time.perf_counter()
        self.log(level, f"[开始] {message}", **kw)
        try:
            yield
        except BaseException as exc:
            self.log(Level.ERROR, f"[失败] {message} (耗时 {time.perf_counter() - start:.3f}s)",
                     exc=exc, **kw)
            raise
        else:
            elapsed = time.perf_counter() - start
            self.log(level, f"[完成] {message} (耗时 {elapsed:.3f}s)", **kw)

    # -- 生命周期 ---------------------------------------------------------
    def flush(self) -> None:
        for h in self.handlers:
            h.flush()


__all__ = ["Logger"]
