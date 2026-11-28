from __future__ import annotations

import os
import sys
import threading
from typing import Optional

_LOCK_NONE = 0
_LOCK_SHARED = 1
_LOCK_EXCLUSIVE = 2

_warned = False


def _use_flock() -> bool:
    return sys.platform != "win32" and hasattr(os, "O_RDWR")


class FileLock:
    """对已打开的文件对象加共享/独占锁, 支持 with 语法与可重入。"""

    def __init__(self, fp, mode: str = "exclusive"):
        self.fp = fp
        self.mode = _LOCK_EXCLUSIVE if mode == "exclusive" else _LOCK_SHARED
        self._depth = 0
        self._tlocal = threading.local()

    # -- 内部 ------------------------------------------------------------
    def _acquire_os(self) -> None:
        global _warned
        try:
            if _use_flock():
                import fcntl
                fcntl.flock(self.fp.fileno(),
                            fcntl.LOCK_EX if self.mode == _LOCK_EXCLUSIVE
                            else fcntl.LOCK_SH)
            elif sys.platform == "win32":
                import msvcrt
                self.fp.seek(0, os.SEEK_SET)
                msvcrt.locking(self.fp.fileno(),
                               msvcrt.LK_LOCK if self.mode == _LOCK_EXCLUSIVE
                               else msvcrt.LK_RLOCK, 1)
            else:
                if not _warned:
                    _warned = True
                    sys.stderr.write("[prolog] 当前平台无可用文件锁, "
                                     "多进程并发写同一文件不安全\n")
        except Exception:
            if not _warned:
                _warned = True
                sys.stderr.write("[prolog] 文件锁不可用, "
                                 "多进程并发写同一文件不安全\n")

    def _release_os(self) -> None:
        try:
            if _use_flock():
                import fcntl
                fcntl.flock(self.fp.fileno(), fcntl.LOCK_UN)
            elif sys.platform == "win32":
                import msvcrt
                self.fp.seek(0, os.SEEK_SET)
                msvcrt.locking(self.fp.fileno(), msvcrt.LK_UNLCK, 1)
        except Exception:
            pass

    # -- 对外 ------------------------------------------------------------
    def acquire(self) -> "FileLock":
        depth = getattr(self._tlocal, "depth", 0)
        if depth > 0:
            setattr(self._tlocal, "depth", depth + 1)
            return self
        self._acquire_os()
        setattr(self._tlocal, "depth", 1)
        return self

    def release(self) -> None:
        depth = getattr(self._tlocal, "depth", 0)
        if depth <= 0:
            return
        if depth > 1:
            setattr(self._tlocal, "depth", depth - 1)
            return
        try:
            self._release_os()
        finally:
            setattr(self._tlocal, "depth", 0)

    def __enter__(self) -> "FileLock":
        return self.acquire()

    def __exit__(self, *exc) -> None:
        self.release()


def lock_file(fp, mode: str = "exclusive") -> Optional[FileLock]:
    """便捷函数: 加锁并返回锁对象 (调用方负责 release 或用 with)。"""
    lock = FileLock(fp, mode)
    return lock.acquire()
