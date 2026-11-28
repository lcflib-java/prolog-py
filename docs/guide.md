# 使用指南（guide.md）

这篇是给第一次接触 Prolog 的人看的。照着走一遍，十来分钟就能把它用进自己的项目。
想查某个函数的完整参数，去看 **api.md**；想搞轮转、异步、并发、恢复这些进阶玩法，去看 **advanced.md**。

---

## 1. 装好它

```bash
pip install .
```

装完后 `import prolog` 能成功就行。这个库没有任何第三方依赖，不会顺手给你装一堆包。

## 2. 最少的代码

```python
from prolog import Prolog

log = Prolog(console=True)
logger = log.get_logger("main")
logger.info("服务启动了")
log.shutdown()
```

三件事而已：建一个 `Prolog` 门面、从它那儿取一个 Logger、打日志。最后那句 `shutdown()` 别省，
异步写和 `.plog` 都靠它把缓冲区刷干净、把索引写回文件头。

## 3. 同时写到几个文件

```python
log = Prolog(console=True, files=[
    {"path": "logs/app.log"},      # 纯文本，人肉看
    {"path": "logs/app.jsonl"},    # 给程序解析
    {"path": "logs/app.plog"},     # 专属格式，可校验可恢复
])
```

格式按后缀自动认，不用额外指定。支持的后缀：`.log` `.txt` `.json` `.jsonl` `.csv` `.xml` `.md` `.html` `.plog`。

## 4. 级别怎么选

从低到高：TRACE → DEBUG → INFO → SUCCESS → WARNING → ERROR → CRITICAL。

- **DEBUG / TRACE**：只有排查问题时才看，生产环境一般关掉。
- **INFO**：正常流程的关键节点，比如"服务启动完成""订单已创建"。
- **SUCCESS**：比 INFO 更醒目的成功提示，属于 Prolog 加的一档。
- **WARNING**：还能跑，但有隐患，比如"内存偏高""配置缺失用了默认值"。
- **ERROR**：某件事失败了，但程序还活着。
- **CRITICAL**：要出大事了，比如数据库连不上、磁盘写满。

只设一次全局门槛，单个 Logger 还可以单独调：

```python
from prolog import Prolog, Level

log = Prolog(level=Level.INFO)
log.get_logger("noisy_module", level=Level.WARNING)   # 这个模块只报警告以上
```

## 5. 把上下文带上

日志里只有"出错了"没用，得知道是谁、哪个请求：

```python
logger.bind(request_id="10086", user="lcf").info("收到请求")
```

`bind()` 返回一个带上下文的 Logger，原来的不受影响，所以可以放心在局部用。

## 6. 异常和耗时

```python
try:
    1 / 0
except ZeroDivisionError as exc:
    logger.exception("算错了", exc)

with log.timer("批量导入"):
    do_import()
```

`exception()` 会把完整堆栈写进日志；`timer()` 会在代码块结束时自动记一条耗时。

## 7. 终端没颜色怎么办

这问题常见：在 IDE 的「运行」面板里跑，INFO 是黑色的；换到 Windows 传统 cmd 也还是黑白。
原因不在配色，而在**终端不解析 ANSI 转义码**。两条路：

- 用真终端跑（VS Code 集成终端、Windows Terminal那种）。
- 直接绕开终端，用 GUI 窗口看日志 —— 见下一节，也见 `advanced.md` 的"GUI 输出"一节。

## 8. 下次接着学

- 想查某个接口的全部参数 → **api.md**
- 轮转、异步、多进程锁、`.plog` 恢复、自定义格式 → **advanced.md**

---

## 文档导航

- **api.md** —— 详细 API 用法：Level、Prolog、Logger、各种 Handler / Formatter、`.plog` 读写与恢复，逐个给参数和示例。查函数签名就翻它。
- **advanced.md** —— 进阶用法：按大小/时间轮转、异步写、多进程文件锁、精细化控级别、`.plog` 当查询库用、自定义 Formatter / Handler、GUI 输出，以及常见坑。

*当前文档：guide.md（使用指南）*
