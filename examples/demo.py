"""完整功能演示。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from prolog import (Prolog, RotatingFileHandler, TextFormatter,
                    JsonFormatter, BinaryFileHandler, AsyncHandler,
                    StreamHandler, binary)

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs")
os.makedirs(OUT, exist_ok=True)

log = Prolog(
    "demo-app",
    level="TRACE",
    console=True,
    files=[
        {"path": os.path.join(OUT, "app.log"), "format": "text"},
        {"path": os.path.join(OUT, "app.jsonl"), "format": "jsonl"},
        {"path": os.path.join(OUT, "app.csv"), "format": "csv"},
        {"path": os.path.join(OUT, "app.xml"), "format": "xml"},
        {"path": os.path.join(OUT, "app.md"), "format": "markdown"},
        {"path": os.path.join(OUT, "app.html"), "format": "html"},
        {"path": os.path.join(OUT, "rot.log"), "type": "rotate",
         "max_bytes": 2048, "backup_count": 3, "format": "text"},
        {"path": os.path.join(OUT, "app.plog"), "type": "binary"},
    ],
    async_write=True,
)

# 1. 全级别输出
log.trace("这是一条 TRACE 明细")
log.debug("调试信息, user_id={}", 10086)
log.info("服务启动完成", host="0.0.0.0", port=8080)
log.success("数据库连接成功")
log.warning("内存使用率偏高", percent=87.3)
log.error("请求第三方接口超时", retry=3)

# 2. 子 logger 与上下文绑定
req_log = log.get_logger("demo-app.http").bind(request_id="a1b2c3", user="alice")
req_log.info("收到 HTTP 请求", path="/api/v1/login", method="POST")
req_log.success("登录成功")

# 3. 异常捕获
try:
    1 / 0
except ZeroDivisionError as exc:
    log.exception("计算出错", exc, x=1, y=0)

# 4. 计时器
with log.timer("批量导入用户", records=1000):
    time.sleep(0.05)

# 5. 直接追加一个异步控制台(演示)
log.root.add_handler(AsyncHandler(StreamHandler()))

log.info("演示结束, 即将 flush")
log.flush()
log.shutdown()

# 6. 读取 / 查询专属 .plog 格式
plog_path = os.path.join(OUT, "app.plog")
print("\n=== .plog 文件信息 ===")
print(binary.inspect(plog_path))
with open(plog_path, "rb") as fp:
    reader = binary.PlogReader(fp)
    print("总记录数:", reader.record_count)
    print("前 3 条:", [r["message"] for r in reader.read_all()[:3]])

print("\n生成文件:")
for f in sorted(os.listdir(OUT)):
    print("  ", f, os.path.getsize(os.path.join(OUT, f)), "bytes")
