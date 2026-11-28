# 进阶用法（advanced.md）

指南和 API 手册都不讲"踩过的坑"和"怎么组合着用"，这篇补上。
适合已经能跑通、现在要把它用进真实项目的场景。基础配置见 **guide.md**，函数签名见 **api.md**。

---

## 1. 文件太大：轮转

按大小切：

```python
log = Prolog(files=[{
    "path": "logs/app.log",
    "rotate": "size",
    "max_bytes": 20 * 1024 * 1024,   # 20MB
    "backup_count": 10,              # 留 10 份历史
}])
```

按时间切：

```python
log = Prolog(files=[{
    "path": "logs/daily.log",
    "rotate": "time",
    "when": "D",        # S 秒 / M 分 / H 时 / D 天 / W 周
    "interval": 1,
    "gzip": True,       # 切完压成 .gz，省空间
}])
```

两者别同时开，选一个就行。

## 2. 别拖慢业务：异步写

```python
log = Prolog(files=[...], async_write=True)
# ... 业务代码 ...
log.shutdown()      # 关键：退出前把队列排空
```

异步就是 `AsyncHandler` 包住真正的 handler，后台线程从队列取记录写盘。队列默认上限 10000，
满了会丢最旧的并提示一次——宁可丢日志也不能把业务卡死。

想只让某一个文件异步：

```python
from prolog import FileHandler, AsyncHandler, JsonFormatter
h = AsyncHandler(FileHandler("logs/slow.log", formatter=JsonFormatter()))
log.get_logger("biz").add_handler(h)
```

## 3. 多进程写同一个文件

`.plog` 写入器打开时加**独占锁**并一直持到关闭，读取器加**共享锁**（多个读可以并发，有写就等）。
Linux / macOS 用 `fcntl`，Windows 用 `msvcrt`，其他平台打印一次提示后不加锁继续跑。

真实效果：4 个进程各写 25 条，最终 100 条一条不少、互不交错。

> 但注意：NFS、FAT32、exFAT 上文件锁可能失效或报错，并发保证就不成立了。这类场景请改成
> "一进程一个文件"或者单进程写、其他进程通过队列投递。

## 4. 精细化控级别

全局 INFO，但让某个吵闹的模块只报 WARNING：

```python
log = Prolog(level=Level.INFO)
log.get_logger("noisy", level=Level.WARNING)
```

只关心错误，就把错误单独导一份：

```python
log = Prolog(files=[
    {"path": "logs/all.log"},
    {"path": "logs/err.log", "level": Level.ERROR},
])
```

## 5. 把 .plog 当查询库用

`.plog` 文件尾有索引，所以按时间区间查不用扫全文件：

```python
from prolog.binary import PlogReader
from prolog import Level

with PlogReader("logs/app.plog") as r:
    print(r.inspect())       # 版本/压缩/记录数/索引位置/文件大小
    for rec in r.read_range(start_ts=1700000000, min_level=Level.WARNING):
        print(rec.local_time, rec.level_name, rec.message)
    if r.errors:
        print("跳过坏记录:", len(r.errors))
```

体检和抢救：

```python
from prolog import verify_plog, recover_plog

print(verify_plog("logs/app.plog"))              # {'valid': 15, 'corrupted': 0, ...}
recover_plog("logs/app.plog", "logs/app_fixed.plog")
```

恢复能力：坏记录正文可读就跳过继续；不可读就一直往后扫（**没有大小上限**）直到找到下一条
校验通过的记录；文件头整个坏掉，`recover_plog` 也能逐条扫回还能通过 CRC32 的记录。

## 6. GUI 输出：绕开不认颜色的终端

传统 cmd 和 IDE「运行」面板不解析 ANSI，INFO 会变黑。与其跟终端较劲，不如自己开窗口：

```python
from prolog import Prolog
from prolog.gui_output import GuiHandler

gui = GuiHandler(title="Prolog 控制台 - LCF")
log = Prolog(console=True, files=[{"path": "logs/app.log"}])
gui.attach(log)                # 挂到 Prolog 实例，终端 + 文件 + GUI 三路同时拿到
logger = log.get_logger("main")
logger.info("服务启动了")       # 窗口里 INFO 是绿色
gui.run()                      # 主线程启动界面，阻塞到窗口关闭，放在最后
```

窗口自带：级别过滤、关键字搜索、暂停、自动滚动开关、清空、导出（TXT / JSON / JSONL / CSV /
XML / Markdown / HTML，外加专属二进制 `.plog`，按后缀识别并自动校验）、行数上限保护，
以及日志**逐字符流式输出**（`delay` 控制每字符间隔毫秒，越大越慢）。

logo 用**图片**渲染（`create_image` 贴 PNG，非画笔），同目录 `logo.png` 优先、否则用内嵌兜底图；
启动页先全屏展开，`draw_logo` 用同一 `progress` 从**左上角**与**右下角**两路对向展开、中间汇合成
完整图像，画完定格 2 秒再进主界面（节奏由 `Splash` 的 `draw_ms` / `hold_ms` 控制）；
`LogoBadge` 是主界面左上角常驻的小 Logo，可嵌进别的 Tk 窗口。

> 线程：`run()` 必须在主线程调用并会阻塞，所有 tkinter 调用都在主线程执行，
> 后台线程里 `emit` / `run` 会触发 `Calling Tcl from different apartment`。

文件位置：`prolog/gui_output.py`，必须放在包内，否则 `from prolog.gui_output import ...` 找不到；
同目录可放一张 `logo.png`，启动页会优先用它。它只依赖标准库 `tkinter`，个别精简版 Linux 镜像没带
tkinter，那种环境就别启用 GUI。

## 7. 自定义 Formatter / Handler

去图标、加字段、换排版，继承 `Formatter`：

```python
from prolog import Formatter

class MyFormatter(Formatter):
    def format(self, record) -> str:
        return f"{record.local_time} [{record.level_name}] {record.message}\n"
```

接到 handler 上：

```python
from prolog import FileHandler
FileHandler("logs/mine.log", formatter=MyFormatter())
```

自定义落地（写进消息队列、上报接口、弹窗告警都行），继承 `Handler` 只实现 `emit`：

```python
from prolog import Handler

class AlertHandler(Handler):
    def emit(self, record):
        if record.level.value >= 50:     # CRITICAL 才告警
            send_sms(record.message)
```

## 8. 常见坑

- **退出不调 `shutdown()`**：异步队列没排空、`.plog` 索引没回写，可能丢最后几条。
- **日志文件里出现 `\033[32m` 乱码**：把带颜色的 Formatter 挂到文件 handler 上了。终端要色、文件要纯文本，两条路分开。
- **`.plog` 追加写读不出来**：老版本有文件头回写 bug，现已修复（用 `r+b` 打开、沿用原压缩设置、关闭时回写计数与索引）。保持同一文件单一写入端最稳。
- **多进程并发写加锁仍乱**：先确认文件系统是不是 NFS / FAT32 / exFAT。
- **`ModuleNotFoundError: prolog.gui_output`**：文件放错了位置，应该在 `prolog/` 包目录内。
- **IDE 运行面板一片黑白**：不是 bug，那个面板不是 TTY；换真终端或用 GUI 输出。

---

## 文档导航

- **guide.md** —— 使用指南：十分钟上手，级别怎么选、文件怎么配、上下文与异常怎么记。第一次用先看它。
- **api.md** —— 详细 API 用法：逐个类与方法给参数、给示例，查函数签名翻它。

*当前文档：advanced.md（进阶用法）*
