# 详细 API 用法（api.md）

这篇是查手册用的：每个类、每个方法给参数、给示例。不解释"为什么这么设计"，
那部分在 **advanced.md**；只想快速跑起来请看 **guide.md**。

---

## 目录

- [Level 与 normalize_level](#level-与-normalize_level)
- [Prolog（门面）](#prolog门面)
- [Logger](#logger)
- [LogRecord](#logrecord)
- [Handler 家族](#handler-家族)
- [Formatter 家族](#formatter-家族)
- [.plog 读写与恢复](#plog-读写与恢复)
- [GUI 输出](#gui-输出)
- [模块级变量](#模块级变量)

---

## Level 与 normalize_level

```python
from prolog import Level, normalize_level

Level.TRACE / DEBUG / INFO / SUCCESS / WARNING / ERROR / CRITICAL
Level.INFO.name        # 'INFO'
Level.INFO.value       # 数值，越大越严重

normalize_level("warn")     # -> Level.WARNING，别名不区分大小写
normalize_level("fatal")    # -> Level.CRITICAL
normalize_level(30)         # -> 按数值取对应级别
```

支持的别名：`warn`→WARNING，`err`→ERROR，`fatal`/`crit`→CRITICAL，`success`/`ok`→SUCCESS。

## Prolog（门面）

```python
Prolog(name="root", level=Level.INFO, console=True,
       console_color=None, files=None, async_write=False)
```

| 参数 | 说明 |
| --- | --- |
| `name` | 根 Logger 的名字 |
| `level` | 全局最低级别，低于它的记录直接丢弃 |
| `console` | 是否往终端输出 |
| `console_color` | 终端是否上色；`None` 表示自动判断 |
| `files` | 文件配置列表，见下 |
| `async_write` | 是否用后台线程异步写文件 |

`files` 里每一项的字段：

```python
{
    "path": "logs/app.log",   # 必填，后缀决定格式
    "level": Level.INFO,      # 可选，这个文件单独的门槛
    "format": "json",         # 可选，显式指定格式名，覆盖后缀推断
    "rotate": "size",         # 可选，"size" 或 "time"
    "max_bytes": 10*1024*1024,# 按大小轮转：单文件上限
    "backup_count": 5,        # 保留几个历史文件
    "when": "D",              # 按时间轮转：S/M/H/D/W
    "interval": 1,            # 轮转间隔
    "gzip": True,             # 轮转后是否压缩
    "compress": True,         # 仅 .plog：是否 zlib 压缩
}
```

方法：

```python
log.get_logger("main", level=None)        # 取（或建）一个 Logger
log.trace/debug/info/success/warning/error/critical(msg, *a, **kw)
log.exception(msg, exc, **kw)             # 带堆栈的错误
log.timer("耗时说明", level=Level.INFO)    # 上下文管理器
log.flush()                               # 刷缓冲区
log.shutdown()                            # 停后台线程、刷盘、收尾，退出前必调
```

## Logger

由 `Prolog.get_logger()` 返回，不直接构造。

```python
logger.info("消息")
logger.bind(k="v").info("带上下文")       # 返回新 Logger，原对象不变
logger.add_handler(handler)               # 挂一个自定义 handler
logger.handlers                           # 当前挂着的 handler 列表
```

`bind()` 里的字段会进 `LogRecord.extra`，最终出现在 JSON 的顶层、CSV 的额外列、Markdown 的 Extra 段。

## LogRecord

一条日志的全部内容，handler 拿到的就是它：

```python
record.level          # Level
record.level_name     # 'INFO'
record.logger_name    # 'main'
record.message        # 格式化后的消息
record.args           # 原始参数
record.extra          # dict，bind 进来的字段
record.exc_info       # str 或 None，异常堆栈文本
record.timestamp      # float，毫秒时间戳
record.local_time     # str，本地时间 'YYYY-MM-DD HH:MM:SS'
record.iso_time       # str，ISO 8601
record.file           # str，源文件路径
record.line           # int，行号
record.func           # str，函数名
```

## Handler 家族

全部继承 `prolog.Handler`，实现 `emit(record)` 即可。

```python
StreamHandler(stream=None, level=None, formatter=None, color=None)
FileHandler(filename, level=None, formatter=None, encoding="utf-8")
RotatingFileHandler(filename, max_bytes=10*1024*1024, backup_count=5, ...)
TimedRotatingFileHandler(filename, when="D", interval=1, backup_count=0, gzip=False, ...)
BinaryFileHandler(filename, level=None, compress=True)   # .plog 专用
AsyncHandler(target, maxsize=10000, ...)                 # 包住别的 handler
NullHandler()
```

公共方法：`handle(record)`（`should_handle` 通过后调 `emit`）、`flush()`、`close()`、
`__enter__` / `__exit__`。写 handler 时覆写 `emit`，出错交给 `handle_error(record)`，不会把业务搞崩。

`StreamHandler` 的 `color` 参数：`True` 强制上色、`False` 强制不上色、`None` 自动判断。

## Formatter 家族

```python
from prolog import (TextFormatter, JsonFormatter, JsonlFormatter,
                    CsvFormatter, XmlFormatter, MarkdownFormatter, HtmlFormatter)

fmt = JsonFormatter()
fmt.format(record)     # -> str，已经带换行
fmt.header()           # -> str，文件开头写一次（CSV 表头、HTML 头、Markdown 标题）
```

- `TextFormatter`：人肉看的那一行，`[时间] 级别 Logger | 消息`
- `JsonFormatter`：完整对象，可读性好
- `JsonlFormatter`：一行一个 JSON，适合流式解析
- `CsvFormatter`：表格，表头固定 + `extra` 展开成额外列
- `XmlFormatter`：`<record>` 节点
- `MarkdownFormatter`：**不带图标**，标题行是 `### INFO - 时间`
- `HtmlFormatter`：自带样式表，浏览器直接打开

想自己写：继承 `Formatter`，实现 `format(self, record) -> str`，可选覆写 `header()`。

## .plog 读写与恢复

```python
from prolog.binary import PlogReader, verify, recover

PlogReader(path)                                  # 上下文管理器
reader.read_range(start_ts=None, end_ts=None, min_level=None)
reader.errors                                     # 非严格模式下跳过的坏记录
reader.inspect()                                 # 文件信息：版本/压缩/记录数/索引位置/文件大小

verify(path)        # -> {'valid': int, 'corrupted': int, 'errors': [...]}
recover(path, out)  # 文件头整个坏掉也能扫回可校验记录，写成新的 .plog
```

顶层也导出了别名：`from prolog import verify_plog, recover_plog`。

读取容错：坏记录正文可读就跳过继续读；不可读就往后扫，直到找到下一条能通过 CRC32 的记录，
**不再有 64KB 的上限**。严格模式下遇到坏记录直接抛异常。

## GUI 输出

```python
from prolog.gui_output import GuiHandler, LogGui, LogoBadge, draw_logo, export_records, verify_plog

gui = GuiHandler(title="Prolog 控制台 - LCF")
gui.attach(log)                # 挂到 Prolog 实例（也可直接 g.emit(record) 手动投一条）
gui.run()                      # 主线程进入 Tk 主循环，阻塞到窗口关闭

gui.emit(record)               # 投一条记录，字段 time/level/name/message/exception
gui.close()
```

> `run()` 必须在**主线程**调用并会阻塞；所有 tkinter 调用都在主线程执行，
> 请勿在后台线程里 `emit` / `run`，否则会报 `Calling Tcl from different apartment`。

`draw_logo(canvas, cx, cy, size, progress)` 用**图片**（`create_image` 贴 PNG，非画笔）渲染 Logo，
`progress` 取 0→1，从**左上角**和**右下角**两路对向展开、中间汇合成完整图像；启动页节奏由
`Splash` 的 `draw_ms`（展开时长，默认 1000ms）与 `hold_ms`（停留时长，默认 2000ms）控制。
`LogoBadge(master, size=96)` 是主界面左上角常驻的小 Logo 组件，可嵌进任意 Tk 窗口。

## 模块级变量

```python
import prolog
prolog.__version__    # '1.0.0'
prolog.__author__     # 'LCF'
prolog.__license__    # 'MIT'
```

---

## 文档导航

- **guide.md** —— 使用指南：十分钟上手，级别怎么选、文件怎么配、上下文与异常怎么记。第一次用先看它。
- **advanced.md** —— 进阶用法：轮转、异步、多进程锁、`.plog` 查询与恢复、自定义 Formatter / Handler、GUI 输出与常见坑。

*当前文档：api.md（详细 API 用法）*
