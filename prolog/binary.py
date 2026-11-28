from __future__ import annotations

import json
import os
import struct
import time
import zlib
from typing import Any, Dict, Iterator, List, Optional, Tuple

from prolog.locking import FileLock

MAGIC = b"PLOG"
VERSION = 0x0100
HEADER_SIZE = 64
_HEADER_FMT = "<4sHHQQQ32s"  # 4+2+2+8+8+8+32 = 64
_HEADER_LEN = struct.calcsize(_HEADER_FMT)
_RECORD_HEAD_FMT = "<IQB"  # length, timestamp_ms, level
_RECORD_HEAD_LEN = struct.calcsize(_RECORD_HEAD_FMT)
_CRC_FMT = "<I"
_CRC_LEN = struct.calcsize(_CRC_FMT)
_FLAG_COMPRESSED = 0x0001

# 单条记录 payload 的合理上限, 超过则视为头部损坏 (防御性)
_MAX_RECORD = 100 * 1024 * 1024
# resync 时最多向前扫描的字节数
_RESYNC_WINDOW = 64 * 1024


class BinaryLogError(Exception):
    """二进制日志读写异常。"""


class PlogWriter:
    """流式写入 .plog 文件, 支持新建与对已有文件追加。"""

    def __init__(self, fp, compress: bool = True, build_index: bool = True,
                 append: bool = False):
        self._fp = fp
        self._compress = compress
        self._build_index = build_index
        self._record_count = 0
        self._index: List[Tuple[int, int]] = []
        self._header_written = False
        self._closed = False
        self._append = append
        if append:
            # 追加模式: 头部已存在, 不再重写占位
            self._header_written = True
        # 整个写入生命周期持独占锁: 跨进程互斥, 同线程可重入
        self._lock = FileLock(fp, "exclusive").acquire()

    # -- 构造: 自动区分新建 / 追加 ---------------------------------------
    @classmethod
    def open(cls, fp, compress: bool = True, build_index: bool = True):
        """根据文件当前内容决定新建还是追加 (加独占锁后判断, 无竞态)。

        返回 (writer, fresh)。fresh=True 表示新建文件。
        """
        lock = FileLock(fp, "exclusive").acquire()
        try:
            fp.seek(0)
            raw = fp.read(_HEADER_LEN)
            if len(raw) >= _HEADER_LEN and raw[:4] == MAGIC:
                writer = cls(fp, compress=compress, build_index=build_index,
                             append=True)
                writer._load_existing(raw)
                return writer, False
            writer = cls(fp, compress=compress, build_index=build_index,
                         append=False)
            writer.write_header()
            return writer, True
        except BaseException:
            lock.release()
            raise

    def _load_existing(self, header_raw: bytes) -> None:
        """解析已有头部, 恢复记录数/压缩标志/索引, 并定位到追加点。"""
        (magic, version, flags, cnt, created, index_off,
         _) = struct.unpack(_HEADER_FMT, header_raw)
        self._record_count = cnt
        # 追加时沿用原文件的压缩标志, 避免新旧记录解码方式不一致
        self._compress = bool(flags & _FLAG_COMPRESSED)
        self._index = []
        if index_off:
            # 载入旧索引, 并将写指针移动到旧索引起点处覆盖它
            self._load_index(index_off)
            self._fp.seek(index_off)
        else:
            # 无索引: 追加到文件末尾
            self._fp.seek(0, os.SEEK_END)

    def _load_index(self, offset: int) -> None:
        self._fp.seek(offset)
        raw = self._fp.read(4)
        if len(raw) < 4:
            return
        (count,) = struct.unpack("<I", raw)
        for _ in range(count):
            chunk = self._fp.read(16)
            if len(chunk) < 16:
                break
            off, ts = struct.unpack("<QQ", chunk)
            self._index.append((off, ts))

    def write_header(self) -> None:
        if self._header_written and not self._append:
            return
        self._fp.seek(0)
        header = struct.pack(
            _HEADER_FMT, MAGIC, VERSION,
            _FLAG_COMPRESSED if self._compress else 0,
            self._record_count, int(time.time() * 1000), 0, b"\x00" * 32,
        )
        self._fp.write(header)
        self._fp.seek(0, os.SEEK_END)
        self._header_written = True

    def write_record(self, data: Dict[str, Any]) -> None:
        if self._closed:
            raise BinaryLogError("写入器已关闭")
        if not self._header_written:
            self.write_header()
        offset = self._fp.tell()
        raw = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
        if self._compress:
            raw = zlib.compress(raw, level=6)
        epoch_ms = int(data.get("epoch_ms", int(time.time() * 1000)))
        level = int(data.get("level_value", 20))
        head = struct.pack(_RECORD_HEAD_FMT, len(raw), epoch_ms, level)
        crc = zlib.crc32(raw) & 0xFFFFFFFF
        self._fp.write(head)
        self._fp.write(raw)
        self._fp.write(struct.pack(_CRC_FMT, crc))
        self._record_count += 1
        if self._build_index:
            self._index.append((offset, epoch_ms))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        # 写索引块 (追加时覆盖旧索引位置, 内容含新旧全部条目)
        index_offset = 0
        if self._build_index and self._index:
            index_offset = self._fp.tell()
            self._fp.write(struct.pack("<I", len(self._index)))
            for off, ts in self._index:
                self._fp.write(struct.pack("<QQ", off, ts))
        # 回写头部: 更新记录总数与索引偏移 (追加场景的关键修复)
        flags = _FLAG_COMPRESSED if self._compress else 0
        header = struct.pack(
            _HEADER_FMT, MAGIC, VERSION, flags, self._record_count,
            int(time.time() * 1000), index_offset, b"\x00" * 32,
        )
        self._fp.seek(0)
        self._fp.write(header)
        self._fp.flush()
        try:
            self._lock.release()
        except Exception:
            pass


class PlogReader:
    """读取 / 查询 .plog 文件, 支持容错读取。"""

    def __init__(self, fp, strict: bool = False):
        self._fp = fp
        self.strict = strict
        self.errors: List[Dict[str, Any]] = []  # 读取过程中跳过的损坏记录
        self._file_size = self._size_of(fp)
        # 共享锁: 允许多个读取器并发, 与写入器的独占锁互斥
        self._lock = FileLock(fp, "shared").acquire()
        try:
            self._parse_header()
        except BaseException:
            self._lock.release()
            raise

    @staticmethod
    def _size_of(fp) -> int:
        try:
            cur = fp.tell()
            fp.seek(0, os.SEEK_END)
            size = fp.tell()
            fp.seek(cur)
            return size
        except Exception:
            return 0

    def _parse_header(self) -> None:
        self._fp.seek(0)
        raw = self._fp.read(_HEADER_LEN)
        if len(raw) < _HEADER_LEN:
            raise BinaryLogError("文件太短, 不是有效的 .plog")
        magic, version, flags, cnt, created, index_off, _ = struct.unpack(
            _HEADER_FMT, raw)
        if magic != MAGIC:
            hint = ""
            if self._file_size > _HEADER_LEN:
                hint = " (若文件头损坏, 可用 recover() 尝试扫描恢复记录)"
            raise BinaryLogError("魔数不匹配, 不是 .plog 文件" + hint)
        self.version = version
        self.flags = flags
        self.record_count = cnt
        self.created_at = created
        self.index_offset = index_off
        self._compressed = bool(flags & _FLAG_COMPRESSED)
        self._index: List[Tuple[int, int]] = []
        if index_off and index_off < self._file_size:
            self._load_index(index_off)

    def _load_index(self, offset: int) -> None:
        self._fp.seek(offset)
        raw = self._fp.read(4)
        if len(raw) < 4:
            return
        (count,) = struct.unpack("<I", raw)
        # 防御: 索引条目数异常时不再信任索引
        max_entries = max(1, self._file_size // 16 + 1)
        if count > max_entries:
            self.errors.append(
                {"offset": offset, "reason": f"索引条目数异常({count}), 已忽略索引"})
            self.index_offset = 0
            return
        for _ in range(count):
            chunk = self._fp.read(16)
            if len(chunk) < 16:
                break
            off, ts = struct.unpack("<QQ", chunk)
            self._index.append((off, ts))

    def _read_at(self, offset: int) -> Dict[str, Any]:
        """精确读取指定偏移的一条记录 (校验失败则抛异常)。"""
        self._fp.seek(offset)
        head = self._fp.read(_RECORD_HEAD_LEN)
        if len(head) < _RECORD_HEAD_LEN:
            raise BinaryLogError(f"记录头截断 @ {offset}")
        length, epoch_ms, level = struct.unpack(_RECORD_HEAD_FMT, head)
        if length > _MAX_RECORD:
            raise BinaryLogError(f"记录长度异常 @ {offset}")
        raw = self._fp.read(length)
        crc_raw = self._fp.read(_CRC_LEN)
        if len(raw) < length or len(crc_raw) < _CRC_LEN:
            raise BinaryLogError(f"记录体截断 @ {offset}")
        (crc,) = struct.unpack(_CRC_FMT, crc_raw)
        if (zlib.crc32(raw) & 0xFFFFFFFF) != crc:
            raise BinaryLogError(f"CRC32 校验失败 @ {offset}")
        if self._compressed:
            raw = zlib.decompress(raw)
        data = json.loads(raw.decode("utf-8"))
        data.setdefault("epoch_ms", epoch_ms)
        return data

    def _try_decode(self, pos: int):
        self._fp.seek(pos)
        head = self._fp.read(_RECORD_HEAD_LEN)
        if len(head) < _RECORD_HEAD_LEN:
            return None, None
        length, epoch_ms, level = struct.unpack(_RECORD_HEAD_FMT, head)
        if length > _MAX_RECORD or level > 100 or epoch_ms <= 0:
            return 0, None  # 头部不可信, 交由 resync
        raw = self._fp.read(length)
        crc_raw = self._fp.read(_CRC_LEN)
        if len(raw) < length or len(crc_raw) < _CRC_LEN:
            return None, None
        (crc,) = struct.unpack(_CRC_FMT, crc_raw)
        next_pos = pos + _RECORD_HEAD_LEN + length + _CRC_LEN
        try:
            if (zlib.crc32(raw) & 0xFFFFFFFF) != crc:
                raise BinaryLogError("crc")
            payload = zlib.decompress(raw) if self._compressed else raw
            data = json.loads(payload.decode("utf-8"))
            data.setdefault("epoch_ms", epoch_ms)
            return next_pos, data
        except Exception:
            return next_pos, None  # 体可读但内容坏, 跳过本条继续

    def _resync(self, pos: int, window: Optional[int] = None) -> Optional[int]:
        fp = self._fp
        limit = _RESYNC_WINDOW if window is None else window
        end = min(self._file_size, pos + limit) if limit else self._file_size
        for cand in range(pos + 1, end):
            fp.seek(cand)
            head = fp.read(_RECORD_HEAD_LEN)
            if len(head) < _RECORD_HEAD_LEN:
                break
            length, epoch_ms, level = struct.unpack(_RECORD_HEAD_FMT, head)
            if length > _MAX_RECORD or level > 100 or epoch_ms <= 0:
                continue
            if cand + _RECORD_HEAD_LEN + length + _CRC_LEN > self._file_size:
                continue
            nxt, data = self._try_decode(cand)
            if data is not None:
                return cand
        return None

    def __iter__(self) -> Iterator[Dict[str, Any]]:
        stop = self.index_offset or self._file_size or 0
        pos = HEADER_SIZE
        while pos < stop:
            next_pos, data = self._try_decode(pos)
            if data is not None:
                yield data
                if next_pos is None or next_pos <= pos:
                    break  # 防御: 位置没有前进, 避免死循环
                pos = next_pos
                continue
            # 坏记录处理
            if next_pos is None:
                # 头部不可信 -> 尝试重同步
                if self.strict:
                    raise BinaryLogError(f"记录损坏且无法定位 @ {pos}")
                self.errors.append({"offset": pos, "reason": "记录头损坏"})
                sync = self._resync(pos)
                if sync is None:
                    break
                pos = sync
                continue
            else:
                # 体损坏但长度可用 -> 跳过本条
                if self.strict:
                    raise BinaryLogError(f"记录校验失败 @ {pos}")
                self.errors.append({"offset": pos, "reason": "记录体校验失败, 已跳过"})
                pos = next_pos
                continue

    def read_all(self) -> List[Dict[str, Any]]:
        return list(self.__iter__())

    def query(self, start_ms: Optional[int] = None,
              end_ms: Optional[int] = None,
              level_min: int = 0) -> List[Dict[str, Any]]:
        """按时间区间与最低级别查询; 遇到坏记录同样跳过并继续。"""
        start_offset = self._find_start_offset(start_ms)
        results: List[Dict[str, Any]] = []
        stop = self.index_offset or self._file_size or 0
        pos = max(start_offset, HEADER_SIZE)
        while pos < stop:
            next_pos, data = self._try_decode(pos)
            if data is not None and (next_pos is None or next_pos <= pos):
                break
            if data is None:
                if next_pos is None:
                    if self.strict:
                        raise BinaryLogError(f"记录损坏且无法定位 @ {pos}")
                    self.errors.append({"offset": pos, "reason": "记录头损坏"})
                    sync = self._resync(pos)
                    if sync is None:
                        break
                    pos = sync
                    continue
                if self.strict:
                    raise BinaryLogError(f"记录校验失败 @ {pos}")
                self.errors.append({"offset": pos, "reason": "记录体校验失败, 已跳过"})
                pos = next_pos
                continue
            epoch_ms = int(data.get("epoch_ms", 0))
            if end_ms is not None and epoch_ms > end_ms:
                # 记录按时间大体递增, 超出上界可提前结束
                break
            if (level_ok(data, level_min)
                    and (start_ms is None or epoch_ms >= start_ms)
                    and (end_ms is None or epoch_ms <= end_ms)):
                results.append(data)
            pos = next_pos  # type: ignore[assignment]
        return results

    def _find_start_offset(self, start_ms: Optional[int]) -> int:
        if start_ms and self._index:
            for off, ts in self._index:
                if ts >= start_ms:
                    return off
        return HEADER_SIZE


def level_ok(data: Dict[str, Any], level_min: int) -> bool:
    if level_min <= 0:
        return True
    return int(data.get("level_value", data.get("level", 20))) >= level_min


def recover(src: str, dst: Optional[str] = None,
            compress: bool = True) -> Dict[str, Any]:
    """文件头损坏时的终极恢复: 不解析头部, 从头到尾扫描可解码记录,
    把能救回来的全部写进一个新的 .plog 文件。

    返回 {'recovered': 条数, 'dst': 新文件路径}。
    """
    dst = dst or (src + ".recovered.plog")
    size = os.path.getsize(src)
    recovered: List[Dict[str, Any]] = []
    with open(src, "rb") as fp:
        pos = 0
        while pos < size:
            fp.seek(pos)
            head = fp.read(_RECORD_HEAD_LEN)
            if len(head) < _RECORD_HEAD_LEN:
                break
            length, epoch_ms, level = struct.unpack(_RECORD_HEAD_FMT, head)
            candidate = None
            fits = pos + _RECORD_HEAD_LEN + length + _CRC_LEN <= size
            if length <= _MAX_RECORD and level <= 100 and epoch_ms > 0 and fits:
                raw = fp.read(length)
                crc_raw = fp.read(_CRC_LEN)
                if len(raw) == length and len(crc_raw) == _CRC_LEN:
                    (crc,) = struct.unpack(_CRC_FMT, crc_raw)
                    if (zlib.crc32(raw) & 0xFFFFFFFF) == crc:
                        try:
                            payload = (zlib.decompress(raw) if compress
                                       else raw)
                            data = json.loads(payload.decode("utf-8"))
                            data.setdefault("epoch_ms", epoch_ms)
                            candidate = data
                            pos += _RECORD_HEAD_LEN + length + _CRC_LEN
                        except Exception:
                            candidate = None
            if candidate is not None:
                recovered.append(candidate)
            else:
                nxt = _scan_next(fp, pos, size, compress)
                if nxt is None:
                    break
                pos = nxt
    with open(dst, "w+b") as out:
        writer = PlogWriter.open(out, compress=compress)[0]
        for data in recovered:
            writer.write_record(data)
        writer.close()
    return {"recovered": len(recovered), "dst": dst}


def _scan_next(fp, pos: int, size: int, compress: bool) -> Optional[int]:
    """从 pos+1 逐字节扫描到文件末尾, 返回第一个可完整解码的位置。"""
    for cand in range(pos + 1, min(size, pos + _RESYNC_WINDOW)):
        fp.seek(cand)
        head = fp.read(_RECORD_HEAD_LEN)
        if len(head) < _RECORD_HEAD_LEN:
            break
        length, epoch_ms, level = struct.unpack(_RECORD_HEAD_FMT, head)
        if length > _MAX_RECORD or level > 100 or epoch_ms <= 0:
            continue
        if cand + _RECORD_HEAD_LEN + length + _CRC_LEN > size:
            continue
        fp.seek(cand)
        saved = fp.tell()
        reader = PlogReader(fp, strict=False)
        try:
            next_pos, data = reader._try_decode(cand)
        finally:
            reader._lock.release()
        if data is not None:
            return cand
    return None


def inspect(path: str) -> Dict[str, Any]:
    """读取 .plog 文件头信息, 用于诊断。"""
    with open(path, "rb") as fp:
        reader = PlogReader(fp)
        return {
            "path": path,
            "version": hex(reader.version),
            "compressed": reader._compressed,
            "record_count": reader.record_count,
            "has_index": bool(reader.index_offset),
            "file_size": reader._file_size,
        }


def verify(path: str) -> Dict[str, Any]:
    """完整扫描文件, 统计有效/损坏记录, 用于体检。"""
    with open(path, "rb") as fp:
        reader = PlogReader(fp, strict=False)
        recs = reader.read_all()
        return {
            "path": path,
            "valid_records": len(recs),
            "corrupt_records": len(reader.errors),
            "errors": reader.errors[:20],
        }
