from __future__ import annotations

import csv
import io
import json
from abc import ABC, abstractmethod
from typing import Dict, List, Optional

from prolog.levels import Level
from prolog.record import LogRecord

# ----------------------------------------------------------------------
# ANSI 颜色
# ----------------------------------------------------------------------
_RESET = "\033[0m"
_COLORS = {
    Level.TRACE: "\033[90m",     # 灰
    Level.DEBUG: "\033[36m",     # 青
    Level.INFO: "\033[32m",      # 绿
    Level.SUCCESS: "\033[1;32m",  # 亮绿
    Level.WARNING: "\033[33m",   # 黄
    Level.ERROR: "\033[31m",     # 红
    Level.CRITICAL: "\033[1;41m",  # 红底
}


def colorize(text: str, level: Level, enabled: bool) -> str:
    if not enabled:
        return text
    return f"{_COLORS.get(level, '')}{text}{_RESET}"


class Formatter(ABC):
    """格式化器基类。"""

    @abstractmethod
    def format(self, record: LogRecord) -> str:
        ...

    def header(self) -> Optional[str]:  # noqa: D401 - 文件头, 可为空
        return None

    def footer(self) -> Optional[str]:
        return None


class TextFormatter(Formatter):
    """人类可读的纯文本格式 (TXT)。"""

    def __init__(self, fmt: str = "[{time}] [{level:<8}] {name} | {message}",
                 datefmt: str = "%Y-%m-%d %H:%M:%S", color: bool = False,
                 render_exc: bool = True):
        self.fmt = fmt
        self.datefmt = datefmt
        self.color = color
        self.render_exc = render_exc

    def format(self, record: LogRecord) -> str:
        timestamp = record.timestamp.astimezone().strftime(self.datefmt)
        level_txt = record.level_name
        if self.color:
            level_txt = colorize(level_txt, record.level, True)
        line = self.fmt.format(
            time=timestamp,
            level=level_txt,
            name=record.logger_name,
            message=record.message,
            thread=record.thread_name,
            process=record.process_id,
            host=record.hostname,
        )
        if record.exc_info and self.render_exc:
            line = f"{line}\n{record.exc_info}"
        if record.extra:
            extra_txt = " ".join(f"{k}={v!r}" for k, v in record.extra.items())
            line = f"{line}  {{{extra_txt}}}"
        return line


class JsonFormatter(Formatter):
    def __init__(self, ensure_ascii: bool = False, indent: Optional[int] = None):
        self.ensure_ascii = ensure_ascii
        self.indent = indent

    def format(self, record: LogRecord) -> str:
        return json.dumps(record.to_dict(), ensure_ascii=self.ensure_ascii,
                          indent=self.indent, default=str)


class JsonlFormatter(Formatter):
    """JSON Lines: 每行一个 JSON 对象, 适合流式与大数据分析。"""

    def format(self, record: LogRecord) -> str:
        return json.dumps(record.to_dict(), ensure_ascii=False, default=str)


class CsvFormatter(Formatter):
    FIELDS: List[str] = ["id", "time", "level", "logger", "message",
                         "thread", "process", "host", "extra", "exc_info"]

    def __init__(self, delimiter: str = ",", fields: Optional[List[str]] = None):
        self.delimiter = delimiter
        self.fields = fields or self.FIELDS

    def header(self) -> str:
        return self.delimiter.join(self.fields)

    def format(self, record: LogRecord) -> str:
        data = record.to_dict()
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=self.fields,
                                delimiter=self.delimiter, extrasaction="ignore")
        row = {k: (json.dumps(v, ensure_ascii=False, default=str)
                   if isinstance(v, (dict, list)) else v)
               for k, v in data.items()}
        writer.writerow(row)
        return buf.getvalue().rstrip("\r\n")


class XmlFormatter(Formatter):
    def header(self) -> str:
        return '<?xml version="1.0" encoding="UTF-8"?>\n<log>'

    def footer(self) -> str:
        return "</log>"

    def format(self, record: LogRecord) -> str:
        data = record.to_dict()
        parts = ["  <record>"]
        for key, value in data.items():
            if value is None:
                value = ""
            parts.append(f"    <{key}>{_escape(str(value))}</{key}>")
        parts.append("  </record>")
        return "\n".join(parts)


class MarkdownFormatter(Formatter):
    def header(self) -> str:
        # 文件开头写一次标题
        return "# 运行日志\n"

    def format(self, record: LogRecord) -> str:
        # 每行日志：级别 + 时间 + logger名 + 消息（无图标）
        lines = [
            f"### {record.level_name} - {record.local_time}",
            f"**Logger**: `{record.logger_name}`  ",
            f"**Message**: {record.message}  ",
        ]
        # 有自定义字段就追加 Extra 段
        if record.extra:
            lines.append("**Extra**:")
            for k, v in record.extra.items():
                lines.append(f"- `{k}`: {v}")
        # 有异常就追加堆栈代码块
        if record.exc_info:
            lines.append(f"\n```\n{record.exc_info}\n```")
        return "\n".join(lines)

class HtmlFormatter(Formatter):
    """输出单条 HTML 片段，由 RotatingFileHandler 决定是否补全页面。"""

    _ROW = ('<tr class="{cls}"><td>{time}</td><td>{level}</td>'
            '<td>{name}</td><td>{msg}</td></tr>')

    def header(self) -> str:
        return (
            "<!DOCTYPE html>\n<html><head><meta charset='utf-8'>"
            "<title>Prolog Log</title><style>"
            "body{font-family:Consolas,monospace;background:#1e1e1e;color:#ddd}"
            "table{border-collapse:collapse;width:100%}"
            "td,th{border:1px solid #444;padding:4px 8px;text-align:left}"
            "th{background:#333}"
            ".DEBUG{color:#4dc4c4}.INFO{color:#5dd15d}.SUCCESS{color:#7CFC00}"
            ".WARNING{color:#e0c341}.ERROR{color:#e06c6c}"
            ".CRITICAL{background:#a11;color:#fff}"
            "</style></head><body><table><thead><tr>"
            "<th>时间</th><th>级别</th><th>Logger</th><th>消息</th>"
            "</tr></thead><tbody>"
        )

    def footer(self) -> str:
        return "</tbody></table></body></html>"

    def format(self, record: LogRecord) -> str:
        return self._ROW.format(
            cls=record.level_name,
            time=record.local_time,
            level=record.level_name,
            name=_escape(record.logger_name),
            msg=_escape(record.message),
        )


def _escape(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


#: 扩展名 -> Formatter 的便捷映射
FORMATTER_MAP = {
    "txt": TextFormatter,
    "log": TextFormatter,
    "json": JsonFormatter,
    "jsonl": JsonlFormatter,
    "csv": CsvFormatter,
    "xml": XmlFormatter,
    "md": MarkdownFormatter,
    "html": HtmlFormatter,
    "htm": HtmlFormatter,
}


def guess_formatter(path: str) -> Formatter:
    """按文件扩展名自动选择格式化器。"""
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else "txt"
    cls = FORMATTER_MAP.get(ext, TextFormatter)
    return cls()
