from __future__ import annotations

import gzip
import os
import queue
import shutil
import sys
import threading
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Optional

from prolog.formatters import (Formatter, HtmlFormatter, JsonFormatter,
                               TextFormatter, guess_formatter)
from prolog.levels import Level, normalize_level
from prolog.record import LogRecord

try:  # Windows 下 COLORTERM/ANSI 支持检测
    import ctypes
except Exception:  # pragma: no cover
    ctypes = None  # type: ignore


def _stream_supports_color(stream) -> bool:
    if not hasattr(stream, "isatty") or not stream.isatty():
        return False
    if os.environ.get("NO_COLOR"):
        return False
    if sys.platform == "win32" and ctypes is not None:
        try:
            kernel32 = ctypes.windll.kernel32
            mode = kernel32.GetConsoleMode(stream.fileno())
            return bool(mode & 0x0004)
        except Exception:
            pass
    return True


class Handler(ABC):
    """处理器基类。"""

    def __init__(self, level: Optional[object] = None,
                 formatter: Optional[Formatter] = None):
        self.level: Optional[Level] = normalize_level(level) if level is not None else None
        self.formatter = formatter
        self._closed = False

    def should_handle(self, record: LogRecord) -> bool:
        if self._closed:
            return False
        if self.level is None:
            return True
        return record.level >= self.level

    def handle(self, record: LogRecord) -> None:
        if not self.should_handle(record):
            return
        try:
            self.emit(record)
        except Exception:
            self.handle_error(record)

    @abstractmethod
    def emit(self, record: LogRecord) -> None:
        ...

    def handle_error(self, record: LogRecord) -> None:  # noqa: D401
        sys.stderr.write(f"[prolog] handler {type(self).__name__} 处理失败\n")

    def flush(self) -> None:  # noqa: D401
        pass

    def close(self) -> None:
        self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class NullHandler(Handler):
    def emit(self, record: LogRecord) -> None:
        pass


class StreamHandler(Handler):
    """控制台输出, 自动检测 TTY 决定是否彩色。"""

    def __init__(self, stream=None, level=None, formatter: Optional[Formatter] = None,
                 color: Optional[bool] = None):
        super().__init__(level=level, formatter=formatter)
        self.stream = stream or sys.stdout
        if color is None:
            color = _stream_supports_color(self.stream)
        if formatter is None:
            self.formatter = TextFormatter(
                fmt="[{time}] {level:<8} {name} | {message}", color=color)
        self.color = color

    def emit(self, record: LogRecord) -> None:
        text = self.formatter.format(record)
        self.stream.write(text + "\n")
        self.flush()

    def flush(self) -> None:
        try:
            self.stream.flush()
        except Exception:
            pass


class FileHandler(Handler):
    """写入单个文本文件, 支持多种格式。"""

    def __init__(self, filename: str, level=None,
                 formatter: Optional[Formatter] = None, mode: str = "a",
                 encoding: str = "utf-8", delay: bool = True):
        super().__init__(level=level, formatter=formatter or guess_formatter(filename))
        self.filename = filename
        self.mode = mode
        self.encoding = encoding
        self._header_written = False
        self._fp = None
        parent = os.path.dirname(os.path.abspath(filename))
        if parent:
            os.makedirs(parent, exist_ok=True)
        if not delay:
            self._open()

    def _open(self):
        if self._fp is None:
            self._fp = open(self.filename, self.mode, encoding=self.encoding)
            header = getattr(self.formatter, "header", lambda: None)()
            if header:
                self._fp.write(header + "\n")
                self._fp.flush()
                self._header_written = True
        return self._fp

    def emit(self, record: LogRecord) -> None:
        fp = self._open()
        fp.write(self.formatter.format(record) + "\n")
        fp.flush()

    def flush(self) -> None:
        if self._fp:
            self._fp.flush()

    def close(self) -> None:
        super().close()
        if self._fp:
            footer = getattr(self.formatter, "footer", lambda: None)()
            if footer and not isinstance(self.formatter, HtmlFormatter):
                self._fp.write(footer + "\n")
            self._fp.close()
            self._fp = None


class RotatingFileHandler(FileHandler):
    """按文件大小轮转, 支持 .gz 压缩与备份数量上限。"""

    def __init__(self, filename: str, max_bytes: int = 10 * 1024 * 1024,
                 backup_count: int = 5, compress: bool = True, **kwargs):
        super().__init__(filename, **kwargs)
        self.max_bytes = max_bytes
        self.backup_count = backup_count
        self.compress = compress
        self._ensure_path()

    def _ensure_path(self):
        if os.path.exists(self.filename):
            self._size = os.path.getsize(self.filename)
        else:
            self._size = 0

    def emit(self, record: LogRecord) -> None:
        text = self.formatter.format(record) + "\n"
        fp = self._open()
        fp.write(text)
        self._size += len(text.encode(self.encoding))
        if self._size >= self.max_bytes:
            fp.close()
            self._fp = None
            self._rotate()
            fp = self._open()
            self._header_written = False
            header = getattr(self.formatter, "header", lambda: None)()
            if header:
                fp.write(header + "\n")
            self._size = 0
        fp.flush()

    def _rotate(self):
        for i in range(self.backup_count - 1, 0, -1):
            src = f"{self.filename}.{i}"
            if os.path.exists(src):
                os.remove(src)
            prev = f"{self.filename}.{i - 1}" if i > 1 else self.filename
            if os.path.exists(prev):
                if self.compress and not prev.endswith(".gz"):
                    with open(prev, "rb") as f_in, gzip.open(prev + ".gz", "wb") as f_out:
                        shutil.copyfileobj(f_in, f_out)
                    os.remove(prev)
                    os.rename(prev + ".gz", f"{self.filename}.{i}.gz")
                else:
                    os.rename(prev, src)
        base = self.filename
        if os.path.exists(base):
            if self.compress:
                with open(base, "rb") as f_in, gzip.open(base + ".1.gz", "wb") as f_out:
                    shutil.copyfileobj(f_in, f_out)
                os.remove(base)
            else:
                os.rename(base, f"{base}.1")


class TimedRotatingFileHandler(FileHandler):
    """按时间轮转: when 支持 'S','M','H','D','midnight','W0'-'W6'。"""

    def __init__(self, filename: str, when: str = "D", interval: int = 1,
                 backup_count: int = 7, **kwargs):
        super().__init__(filename, **kwargs)
        self.when = when
        self.interval = interval
        self.backup_count = backup_count
        self._rollover_at = self._compute_next()

    def _compute_next(self) -> float:
        now = datetime.now(timezone.utc)
        if self.when == "S":
            return now.timestamp() + self.interval - (now.second % self.interval)
        if self.when == "M":
            return now.replace(second=0, microsecond=0).timestamp() + self.interval * 60
        if self.when == "H":
            return now.replace(minute=0, second=0, microsecond=0).timestamp() + self.interval * 3600
        if self.when == "D":
            return now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() + self.interval * 86400
        if self.when == "midnight":
            return now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() + 86400
        return now.timestamp() + 86400

    def emit(self, record: LogRecord) -> None:
        if record.timestamp.timestamp() >= self._rollover_at:
            self._do_rollover()
            self._rollover_at = self._compute_next()
        super().emit(record)

    def _do_rollover(self):
        if self._fp:
            self._fp.close()
            self._fp = None
        suffix = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        rotated = f"{self.filename}.{suffix}"
        if os.path.exists(self.filename):
            os.rename(self.filename, rotated)
        files = sorted(
            f for f in os.listdir(os.path.dirname(self.filename) or ".")
            if f.startswith(os.path.basename(self.filename) + "."))
        while len(files) > self.backup_count:
            old = os.path.join(os.path.dirname(self.filename), files.pop(0))
            try:
                os.remove(old)
            except OSError:
                pass


class BinaryFileHandler(Handler):
    """写入专属 .plog 二进制格式。"""

    def __init__(self, filename: str, level=None, compress: bool = True,
                 build_index: bool = True):
        super().__init__(level=level, formatter=JsonFormatter())
        self.filename = filename
        self.compress = compress
        self.build_index = build_index
        self._writer = None
        self._fp = None
        parent = os.path.dirname(os.path.abspath(filename))
        if parent:
            os.makedirs(parent, exist_ok=True)
        # 新文件: 写头; 已有文件: r+b 打开并「真追加」(回写头与索引)
        self._fresh = not os.path.exists(filename) or os.path.getsize(filename) == 0
        self._open()

    def _open(self):
        from prolog.binary import PlogWriter
        if self._fresh:
            self._fp = open(self.filename, "wb+")
        else:
            # r+b: 可读写且不截断, 允许回写头部与覆盖旧索引块
            self._fp = open(self.filename, "r+b")
        self._writer, _is_fresh = PlogWriter.open(
            self._fp, compress=self.compress, build_index=self.build_index)
        self._fresh = _is_fresh

    def emit(self, record: LogRecord) -> None:
        data = record.to_dict()
        data["level_value"] = int(record.level)
        if self._writer is None:
            self._open()
        lock = None
        try:
            from prolog.locking import FileLock
            lock = FileLock(self._fp, "exclusive").acquire()
            self._writer.write_record(data)
            self._fp.flush()
        except Exception as exc:  # 日志绝不能把业务搞崩
            import sys
            sys.stderr.write(f"[prolog] 写入 {self.filename} 失败: {exc}\n")
        finally:
            if lock is not None:
                try:
                    lock.release()
                except Exception:
                    pass

    def close(self) -> None:
        super().close()
        if self._writer:
            try:
                self._writer.close()
            finally:
                if self._fp:
                    self._fp.close()
                    self._writer = None
                    self._fp = None


class AsyncHandler(Handler):
    """后台线程队列包装, 让任何 Handler 都异步写入不阻塞调用方。"""

    def __init__(self, target: Handler, maxsize: int = 10000,
                 block_when_full: bool = False, drop_when_full: bool = True):
        super().__init__(level=target.level, formatter=target.formatter)
        self.target = target
        self.block_when_full = block_when_full
        self.drop_when_full = drop_when_full
        self._queue: "queue.Queue[Optional[LogRecord]]" = queue.Queue(maxsize=maxsize)
        self._thread = threading.Thread(target=self._worker, daemon=True,
                                        name="prolog-async")
        self._stop = threading.Event()
        self._thread.start()

    def emit(self, record: LogRecord) -> None:
        if self._stop.is_set():
            return
        try:
            if self.block_when_full:
                self._queue.put(record)
            else:
                self._queue.put_nowait(record)
        except queue.Full:
            if self.drop_when_full:
                return
            self._queue.put(record)

    def _worker(self) -> None:
        while not self._stop.is_set() or not self._queue.empty():
            try:
                record = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if record is None:
                break
            try:
                self.target.handle(record)
            finally:
                self._queue.task_done()

    def flush(self) -> None:
        self._queue.join()
        self.target.flush()

    def close(self) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        self._thread.join(timeout=3.0)
        self.target.close()
        super().close()
