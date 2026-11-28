from __future__ import annotations

import os
import sys
from typing import Any, Dict, Optional, Sequence, Union

from prolog.formatters import (Formatter, HtmlFormatter, JsonFormatter,
                               JsonlFormatter, MarkdownFormatter,
                               TextFormatter, XmlFormatter, guess_formatter)
from prolog.handlers import (AsyncHandler, BinaryFileHandler, FileHandler,
                             Handler, NullHandler, RotatingFileHandler,
                             StreamHandler, TimedRotatingFileHandler)
from prolog.levels import Level, normalize_level
from prolog.logger import Logger

_FORMATTERS = {
    "text": TextFormatter, "txt": TextFormatter,
    "json": JsonFormatter, "jsonl": JsonlFormatter,
    "xml": XmlFormatter, "markdown": MarkdownFormatter, "md": MarkdownFormatter,
    "html": HtmlFormatter,
}


class Prolog:

    def __init__(self, name: str = "root", level: object = Level.INFO,
                 console: bool = True, console_color: Optional[bool] = None,
                 files: Optional[Sequence[Dict[str, Any]]] = None,
                 async_write: bool = False):
        self.name = name
        self.root = Logger(name, level=level)
        self._loggers: Dict[str, Logger] = {name: self.root}
        if console:
            self.root.add_handler(StreamHandler(color=console_color))
        if files:
            for cfg in files:
                self.root.add_handler(self._build_file_handler(cfg, async_write))

    # -- 构造辅助 ---------------------------------------------------------
    @staticmethod
    def _build_file_handler(cfg: Dict[str, Any], async_write: bool) -> Handler:
        path = cfg["path"]
        fmt_name = cfg.get("format")
        if fmt_name:
            fmt_cls = _FORMATTERS.get(fmt_name.lower())
            formatter = fmt_cls() if fmt_cls else TextFormatter()
        else:
            formatter = guess_formatter(path)
        kind = cfg.get("type", "auto")
        level = cfg.get("level")
        if path.endswith(".plog") or kind == "binary":
            handler: Handler = BinaryFileHandler(path, level=level,
                                                 compress=cfg.get("compress", True))
        elif kind == "rotate" or cfg.get("max_bytes"):
            handler = RotatingFileHandler(
                path, level=level, formatter=formatter,
                max_bytes=cfg.get("max_bytes", 10 * 1024 * 1024),
                backup_count=cfg.get("backup_count", 5),
                compress=cfg.get("compress", True))
        elif kind == "time" or cfg.get("when"):
            handler = TimedRotatingFileHandler(
                path, level=level, formatter=formatter,
                when=cfg.get("when", "D"),
                interval=cfg.get("interval", 1),
                backup_count=cfg.get("backup_count", 7))
        else:
            handler = FileHandler(path, level=level, formatter=formatter)
        if async_write or cfg.get("async"):
            handler = AsyncHandler(handler)
        return handler

    # -- 获取子 Logger ----------------------------------------------------
    def get_logger(self, name: str, level: Optional[object] = None) -> Logger:
        if name in self._loggers:
            return self._loggers[name]
        child = Logger(name, level=level, parent=self.root)
        self._loggers[name] = child
        return child

    # -- 快捷方法 ----------------------------------------
    def trace(self, msg: str, *a: Any, **kw: Any) -> None:
        self.root.trace(msg, *a, **kw)

    def debug(self, msg: str, *a: Any, **kw: Any) -> None:
        self.root.debug(msg, *a, **kw)

    def info(self, msg: str, *a: Any, **kw: Any) -> None:
        self.root.info(msg, *a, **kw)

    def success(self, msg: str, *a: Any, **kw: Any) -> None:
        self.root.success(msg, *a, **kw)

    def warning(self, msg: str, *a: Any, **kw: Any) -> None:
        self.root.warning(msg, *a, **kw)

    def error(self, msg: str, *a: Any, **kw: Any) -> None:
        self.root.error(msg, *a, **kw)

    def critical(self, msg: str, *a: Any, **kw: Any) -> None:
        self.root.critical(msg, *a, **kw)

    def exception(self, msg: str, exc: BaseException, **kw: Any) -> None:
        self.root.exception(msg, exc, **kw)

    def timer(self, message: str, level: object = Level.INFO, **kw: Any):
        return self.root.timer(message, level=level, **kw)

    def flush(self) -> None:
        self.root.flush()

    def shutdown(self) -> None:
        for logger in self._loggers.values():
            for handler in logger.handlers:
                try:
                    handler.close()
                except Exception:
                    pass


__all__ = ["Prolog"]
