"""多进程并发写同一 .plog + 大段头部损坏恢复 测试"""
import os, sys, struct, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from concurrent.futures import ProcessPoolExecutor
import json as _json
import zlib

from prolog.binary import (PlogWriter, PlogReader, verify, recover,
                           HEADER_SIZE, _RECORD_HEAD_FMT, _CRC_LEN)

TMP = tempfile.mkdtemp(prefix="prolog_test_")


def _rec(offset, n):
    return {"epoch_ms": 1000 + n, "level_value": 20, "n": offset * 1000 + n}


def writer_main(args):
    import json as _j  # 避免与 tests/json.py 同名冲突
    path, tag, count = args
    from prolog.binary import PlogWriter as _W
    with open(path, "r+b" if os.path.exists(path) and os.path.getsize(path)
              else "wb+") as fp:
        w, _ = _W.open(fp, compress=False)
        for i in range(count):
            w.write_record({"epoch_ms": 1000 + i, "level_value": 20,
                            "tag": tag, "i": i})
        w.close()
    return tag


def test_multiprocess_concurrent(path, procs=4, per=25):
    args = [(path, f"p{p}", per) for p in range(procs)]
    with ProcessPoolExecutor(max_workers=procs) as ex:
        list(ex.map(writer_main, args))
    with open(path, "rb") as fp:
        recs = PlogReader(fp, strict=False).read_all()
    tags = {}
    for r in recs:
        tags[r["tag"]] = tags.get(r["tag"], 0) + 1
    assert len(recs) == procs * per, f"记录数 {len(recs)} != {procs*per}"
    assert len(tags) == procs, f"写入器交错: {tags}"
    assert all(v == per for v in tags.values()), tags
    info = verify(path)
    assert info["valid_records"] == procs * per and info["corrupt_records"] == 0
    return f"多进程 {procs}x{per}={len(recs)} 条, 各进程记录完整无交错"


def test_huge_header_corruption(path):
    # 正常写 20 条
    with open(path, "wb+") as fp:
        w, _ = PlogWriter.open(fp, compress=False)
        for i in range(20):
            w.write_record(_rec(0, i))
        w.close()
    # 破坏头部之后的 200KB (远超 64KB 旧窗口), 再接 10 条好记录
    with open(path, "r+b") as fp:
        fp.seek(HEADER_SIZE)
        fp.write(b"\xff" * (200 * 1024))
        fp.seek(0, os.SEEK_END)
        for i in range(20, 30):
            raw = _json.dumps(_rec(0, i)).encode()
            fp.write(struct.pack(_RECORD_HEAD_FMT, len(raw), 1000 + i, 20))
            fp.write(raw)
            fp.write(struct.pack("<I", zlib.crc32(raw) & 0xFFFFFFFF))
    with open(path, "rb") as fp:
        recs = PlogReader(fp, strict=False).read_all()
    assert len(recs) >= 10, f"仅恢复 {len(recs)} 条"
    assert recs[-1]["n"] == 1029, "尾部记录应完整恢复"
    # 头部彻底损坏 -> recover() 兜底
    with open(path, "r+b") as fp:
        fp.seek(0)
        fp.write(b"XXXX")
    out = os.path.join(TMP, "rescued.plog")
    info = recover(path, out, compress=False)
    assert info["recovered"] >= 10, info
    with open(out, "rb") as fp:
        assert len(PlogReader(fp, strict=False).read_all()) == info["recovered"]
    return f"200KB 头部损坏后恢复 {len(recs)} 条; 头损坏后 recover 救回 {info['recovered']} 条"


if __name__ == "__main__":
    print(test_multiprocess_concurrent(os.path.join(TMP, "concurrent.plog")))
    print(test_huge_header_corruption(os.path.join(TMP, "corrupt.plog")))
    print("全部通过")
