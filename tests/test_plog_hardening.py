"""针对两个已修复限制的验证脚本:

1) 追加写 .plog: 多轮打开追加、跨“进程”追加, 记录数正确、全部可读
2) 容错读取: 记录体损坏可跳过、头部损坏可重同步, 不整体中断
运行:  python tests/test_plog_hardening.py
"""
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from prolog.binary import (HEADER_SIZE, PlogReader, PlogWriter, verify,
                           inspect)
from prolog.handlers import BinaryFileHandler
from prolog.record import LogRecord
from prolog.levels import Level


def make_record(msg, level=Level.INFO):
    return LogRecord(level=level, message=msg, logger_name="t")


def test_append_rounds():
    """多轮打开同一文件追加, 每次都应有完整可见。"""
    path = os.path.join(tempfile.mkdtemp(), "t.plog")
    total = 0
    for round_idx in range(3):
        h = BinaryFileHandler(path, compress=True)
        for i in range(5):
            h.emit(make_record(f"round{round_idx}-msg{i}"))
        h.close()
        total += 5
        with open(path, "rb") as fp:
            r = PlogReader(fp)
            got = r.read_all()
        assert len(got) == total, f"第{round_idx}轮期望{total}条, 实际{len(got)}"
    # 头部记录数也应等于总数
    info = inspect(path)
    assert info["record_count"] == total, info
    print(f"[PASS] 多轮追加写: 共 {total} 条, 头部计数一致")


def test_append_uncompressed_then_read():
    path = os.path.join(tempfile.mkdtemp(), "t.plog")
    BinaryFileHandler(path, compress=False)._writer  # noop
    h = BinaryFileHandler(path, compress=False)
    for i in range(4):
        h.emit(make_record(f"a{i}"))
    h.close()
    h2 = BinaryFileHandler(path, compress=False)  # 追加, 沿用不压缩
    for i in range(4):
        h2.emit(make_record(f"b{i}"))
    h2.close()
    with open(path, "rb") as fp:
        got = PlogReader(fp).read_all()
    assert len(got) == 8, len(got)
    assert inspect(path)["compressed"] is False
    print("[PASS] 非压缩追加 + 压缩标志沿用一致")


def test_corrupt_payload_skipped():
    """破坏某条记录的 payload, 读取应跳过该条并继续。"""
    path = os.path.join(tempfile.mkdtemp(), "t.plog")
    h = BinaryFileHandler(path)
    for i in range(10):
        h.emit(make_record(f"msg{i}"))
    h.close()
    # 破坏第 5 条记录体: 定位到第 3 条之后翻转字节
    with open(path, "r+b") as fp:
        # 顺序定位到第 5 条
        fp.seek(HEADER_SIZE)
        from prolog.binary import _RECORD_HEAD_FMT, _RECORD_HEAD_LEN
        target = None
        for idx in range(5):
            pos = fp.tell()
            head = fp.read(_RECORD_HEAD_LEN)
            length, ts, lvl = struct.unpack(_RECORD_HEAD_FMT, head)
            if idx == 4:
                target = pos + _RECORD_HEAD_LEN + 3  # payload 内某字节
            fp.seek(pos + _RECORD_HEAD_LEN + length + 4)
        fp.seek(target)
        b = fp.read(1)
        fp.seek(target)
        fp.write(bytes([b[0] ^ 0xFF]))
    with open(path, "rb") as fp:
        r = PlogReader(fp, strict=False)
        got = r.read_all()
    # 10 条中坏 1 条, 应读到 9 条且记录了 1 个错误
    assert len(got) == 9, len(got)
    assert len(r.errors) == 1, r.errors
    rep = verify(path)
    assert rep["valid_records"] == 9 and rep["corrupt_records"] == 1, rep
    print("[PASS] 记录体损坏: 跳过 1 条, 正常读到 9 条")


def test_corrupt_header_resync():
    """破坏记录头, 应通过重同步恢复后续记录。"""
    path = os.path.join(tempfile.mkdtemp(), "t.plog")
    h = BinaryFileHandler(path)
    for i in range(6):
        h.emit(make_record(f"msg{i}"))
    h.close()
    from prolog.binary import _RECORD_HEAD_LEN
    with open(path, "r+b") as fp:
        # 破坏第 2 条记录头 (写入乱码)
        fp.seek(HEADER_SIZE)
        fp.seek(HEADER_SIZE + _RECORD_HEAD_LEN + 10)  # 第2条头附近
        fp.write(b"\xde\xad\xbe\xef\x00\x01\x02\x03\x04\x05\x06\x07\x08")
    with open(path, "rb") as fp:
        r = PlogReader(fp, strict=False)
        got = r.read_all()
    # 第 1 条可读, 第 2 条头坏触发 resync, 后续应尽量恢复
    assert len(got) >= 4, len(got)
    print(f"[PASS] 记录头损坏重同步: 恢复读到 {len(got)}/6 条")


if __name__ == "__main__":
    test_append_rounds()
    test_append_uncompressed_then_read()
    test_corrupt_payload_skipped()
    test_corrupt_header_resync()
    print("\n全部通过 ✅")
