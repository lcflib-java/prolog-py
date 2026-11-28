# Prolog

> 专业、功能丰富、实用的 Python 日志库。**运行时零第三方依赖**，支持 TXT / JSON / JSONL / CSV / XML / Markdown / HTML 七种文本格式，外加自研专属二进制格式 **`.plog`**；Windows / Linux / macOS 全平台可用，附带可选的 GUI 日志窗口。

**作者：LCF** · 邮箱：422736168@qq.com · 许可：MIT · 要求：Python 3.8+

---

## 目录

- [安装](#安装)
- [快速开始](#快速开始)
- [核心功能](#核心功能)
- [GUI 日志窗口](#gui-日志窗口)
- [专属格式 .plog](#专属格式-plog)
- [项目结构](#项目结构)
- [依赖说明](#依赖说明)
- [常见问题](#常见问题)
- [许可](#许可)

---

## 安装

```bash
# 从源码安装
pip install .

# 正常安装
pip install prolog-py

# 需要 GUI 日志窗口时，额外装可选依赖（仅老 Windows 才需要）
pip install ".[color]"
```

> GUI 窗口基于标准库 `tkinter`，**无需额外安装**；`color` 这一项只为兼容 Windows 10 之前的传统 cmd。

---

## 快速开始

```python
from prolog import Prolog

log = Prolog(console=True, files=[{"path": "logs/app.log"}])
logger = log.get_logger("main")

logger.info("服务启动了")
logger.success("初始化完成")
logger.warning("内存偏高")
log.shutdown()
```

运行后在终端看到：

```
[2026-11-28 17:34:59] INFO     main | 服务启动了
```

多写几种格式也不用改代码，按后缀自动识别：

```python
log = Prolog(console=True, files=[
    {"path": "logs/app.log"},      # 纯文本
    {"path": "logs/app.jsonl"},    # JSON Lines
    {"path": "logs/app.csv"},      # 表格
    {"path": "logs/app.md"},       # Markdown（已去掉图标）
    {"path": "logs/app.plog"},     # 专属二进制格式
])
```

---

## 核心功能

### 日志级别

TRACE / DEBUG / INFO / SUCCESS / WARNING / ERROR / CRITICAL，别名 `WARN`、`FATAL` 也可用。

```python
from prolog import Prolog, Level

log = Prolog(level=Level.DEBUG)          # 全局最低级别
log.get_logger("noise", level=Level.WARNING)  # 单个 Logger 单独控级别
```

### 带上下文

```python
logger.bind(request_id="10086", user="lcf").info("收到请求")
```

### 记录异常与耗时

```python
try:
    1 / 0
except ZeroDivisionError as exc:
    logger.exception("算错了", exc)

with log.timer("批量导入"):
    do_import()
```

### 轮转与异步

```python
log = Prolog(files=[
    {"path": "logs/app.log", "rotate": "size", "max_bytes": 10 * 1024 * 1024, "backup_count": 5},
    {"path": "logs/daily.log", "rotate": "time", "when": "D", "gzip": True},
], async_write=True)
```

---

## GUI 日志窗口

命令行终端（尤其 Windows 传统 cmd、IDE 的「运行」面板）默认不解析 ANSI 转义码，
彩色日志会退化成黑白——这不是配色写错，而是终端本身不认。
**方法**：`gui_output.py` 用标准库 `tkinter` 开独立窗口渲染日志，
颜色、排版、logo 全部由程序自己掌控。

**放置位置**：`prolog/gui_output.py`，即放进 `prolog` 包目录，与 `core.py` / `handlers.py` 同级；同目录放一张 `logo.png`（你自己的图标），启动页会优先用它，找不到则用文件内嵌兜底图。

`GuiHandler` 真实可用的方法只有三个：`emit(record)` 投一条记录、`attach(prolog)` 挂到 Prolog 实例、`run()` 启动界面（阻塞到窗口关闭）。标准接法：

```python
from prolog import Prolog
from prolog.gui_output import GuiHandler

gui = GuiHandler(title="Prolog 控制台 - LCF")
log = Prolog(console=True, files=[{"path": "logs/app.log"}])

gui.attach(log)                # 把 GUI 挂到 Prolog 实例
logger = log.get_logger("main")
logger.info("服务启动了")       # 窗口里 INFO 是绿色

gui.run()                      # 主线程启动界面，阻塞到窗口关闭，放在最后
log.shutdown()
```

也可以不用 `attach`，手动投递记录：

```python
from prolog.gui_output import GuiHandler
g = GuiHandler(title="Prolog 控制台")
g.emit(record)                 # record 需含 time/level/name/message/exception
g.run()
```

> 注意：`run()` 必须在**主线程**调用并会阻塞；所有 tkinter 调用都跑在主线程，请勿在后台线程里 `emit` 或 `run`，否则会触发 `Calling Tcl from different apartment`。启动动画期间要自动投递内容，用 `after` 定时投递即可。

窗口能力一览：

- **配色**：INFO 绿、SUCCESS 亮绿、WARNING 黄、ERROR 红、CRITICAL 红底白字，不再依赖终端。
- **过滤**：按最低级别筛选，按关键字搜索（Logger 名 + 消息）。
- **控制**：暂停接收、自动滚动开关、一键清空。
- **导出**：TXT / JSON / JSONL / CSV / XML / Markdown / HTML，外加专属二进制 `.plog`，按文件后缀自动识别；导出后自动校验并提示有效/损坏条数。
- **日志流式输出**：日志逐字符吐出（`delay` 控制每字符间隔毫秒，越大越慢）。
- **logo 启动页**：使用图片（`create_image` 贴 PNG，非画笔）渲染；启动时先弹启动页，Logo 从**左上角**和**右下角**两路对向展开、在中间汇合成完整图像，随后定格 2 秒再进入主界面。节奏由 `Splash` 的 `draw_ms`（展开时长，默认 1000ms）和 `hold_ms`（停留时长，默认 2000ms）控制；主界面左上角另有一个常驻小 Logo（`LogoBadge`）。

```python
from prolog.gui_output import LogoBadge
badge = LogoBadge(master, size=96)   # 左上角常驻小 Logo
```

---

## 专属格式 .plog

`.plog` 是 Prolog 自研的二进制日志格式：文件头带魔数 `PLOG`、每条记录带 CRC32 校验、
支持 zlib 压缩、文件尾带索引，可反复追加写、可并发写（文件锁）、损坏可恢复。

```python
from prolog import Prolog, verify_plog, recover_plog

log = Prolog(files=[{"path": "logs/app.plog"}])   # 后缀即格式
# ... 写日志 ...
log.shutdown()

print(verify_plog("logs/app.plog"))               # {'valid': 15, 'corrupted': 0, ...}
recover_plog("logs/app.plog", "logs/app_fixed.plog")  # 文件头损坏也能救
```

读取与查询：

```python
from prolog.binary import PlogReader

with PlogReader("logs/app.plog") as r:
    for rec in r.read_range(start_ts, end_ts, min_level=Level.WARNING):
        print(rec.local_time, rec.message)
```

---

## 项目结构

```
prolog-py/
├── pyproject.toml
├── README.md
├── docs/
│   ├── guide.md        使用指南：十分钟上手
│   ├── api.md          详细 API：逐个接口的参数与示例
│   └── advanced.md     进阶用法：轮转、异步、并发、恢复、自定义
├── examples/
│   └── demo.py
├── prolog/
│   ├── __init__.py     对外导出
│   ├── _version.py     版本号 / 作者 / 许可
│   ├── levels.py       级别定义
│   ├── record.py       LogRecord
│   ├── formatters.py   七种文本格式
│   ├── handlers.py     终端 / 文件 / 轮转 / 二进制 / 异步
│   ├── locking.py      跨平台文件锁
│   ├── binary.py       .plog 读写 / 校验 / 恢复
│   ├── core.py         Prolog 门面
│   ├── logger.py       Logger
│   ├── gui_output.py   ★ GUI 日志窗口 + LCF logo
│   └── py.typed
└── tests/
```

---

## 依赖说明

**运行时零第三方依赖**，逐行核过 import，只用到标准库：

```
os sys time json struct zlib csv io gzip queue shutil
threading socket traceback uuid enum dataclasses contextlib
abc datetime typing ctypes fcntl(Linux/macOS) msvcrt(Windows)
tkinter(GUI 可选)
```

- 彩色终端输出用 ANSI 转义码自行实现。
- `.plog` 压缩用标准库 `zlib`。
- 文件锁用 `fcntl` / `msvcrt`，非支持平台自动降级为不加锁并提示一次。
- GUI 用标准库 `tkinter`，Windows / macOS 官方 Python 安装包自带。
- 测试也只用标准库（`tempfile`、`concurrent.futures`），`python tests/xxx.py` 直接跑。

**可选依赖**：`pip install ".[color]"` 仅在需要兼容 Windows 10 之前的传统 cmd 时安装 colorama。

---

## 常见问题

**Q：INFO 显示成黑色？**
A：多半是输出面板不是真正的终端（`isatty()` 为 False），颜色被主动关掉了。换真终端，或直接用 GUI 窗口。

**Q：传统 cmd 里还是黑白？**
A：cmd 默认不开 ANSI 解析。库启动时会用 `ctypes` 调 Win32 API 打开虚拟终端开关；仍不行就 `pip install colorama` 或改用 GUI 输出。

**Q：多个进程写同一个 `.plog` 安全吗？**
A：有文件锁保证不交错。但 NFS、FAT32、exFAT 上锁可能失效，这类场景请避免并发写。

**Q：`.plog` 文件损坏了怎么办？**
A：`verify_plog()` 体检，`recover_plog()` 抢救，文件头整个坏掉也能扫回还能校验通过的记录。

---

## 许可

MIT License © LCF

---

## 感谢您的使用，希望您可以给我一颗star，这对我很重要！

## 联系

**个人QQ：** 422736168
**官方交流群名称** hashvault官方交流群
**交流群群号** 788541297

## 更多详情请看docs目录里面三个介绍文件和examples
