"""从文件名中解析拍摄日期。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

MIN_YEAR = 1970
MAX_YEAR = 2100

# 年份在前的日期，可选时间。兼容 20230115 / 2023-01-15 / 2023.01.15 / 2023年01月15日，
# 时间兼容 123456 / 12:34:56 / 12.34.56 / 12时34分56秒，以及末尾的毫秒或序号。
_DATE_RE = re.compile(
    r"""(?x)
    (?<!\d)
    (?P<y>(?:19|20)\d{2})
    [-_.年/\s]? (?P<m>\d{1,2}) [-_.月/\s]? (?P<d>\d{1,2})
    (?: 日 \s* | [\sT_-]? )
    (?:
        (?P<H>[01]\d|2[0-3]) [:时点._-]? (?P<M>[0-5]\d)
        (?: [:分._-]? (?P<S>[0-5]\d) )? 秒?
        (?: [._-]? \d{1,9} )?
    )?
    (?!\d)
    """
)

# 10 位秒级时间戳（2001-2033），13 位毫秒级时间戳。
_TS_RE = re.compile(r"(?<!\d)(1\d{12}|1\d{9})(?!\d)")

# 文件名里的哈希/十六进制串（如 b198775baee3c1321849f723046fa6d3），
# 其中的数字片段容易被当成日期或时间戳，需要整体排除。
_TOKEN_RE = re.compile(r"[0-9A-Za-z]+")
_HEX_RE = re.compile(r"[0-9a-fA-F]+$")


def _in_hash(stem: str, pos: int) -> bool:
    """pos 落在纯十六进制长串（哈希/UUID 片段）里时返回 True。"""
    for token in _TOKEN_RE.finditer(stem):
        if token.start() <= pos < token.end():
            text = token.group(0)
            if len(text) < 16 or not _HEX_RE.match(text):
                return False
            return any(ch in "abcdefABCDEF" for ch in text)
    return False


@dataclass(frozen=True)
class ParsedDate:
    """文件名中解析出的拍摄时间。"""

    value: datetime
    has_time: bool
    matched: str
    # 时间来自 10/13 位时间戳（微信 wx_camera_、mmexport、纯数字导出名等），
    # 这类名字是应用导出时重命名的，文件里残留的时间往往不可信，写入时以它为准。
    from_timestamp: bool = False

    @property
    def exif_text(self) -> str:
        return self.value.strftime("%Y:%m:%d %H:%M:%S")


def _valid(year: int, month: int, day: int, hour: int = 0, minute: int = 0, second: int = 0) -> datetime | None:
    if not MIN_YEAR <= year <= MAX_YEAR:
        return None
    try:
        return datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None


def parse_filename(name: str) -> ParsedDate | None:
    """从文件名（可含扩展名）解析日期，取第一个有效匹配。"""
    stem = name.rsplit(".", 1)[0] if "." in name else name

    # 逐个匹配；某个候选不合法（如 uuid 里的数字被误看成日期）时从下一位重新找，
    # 避免无效匹配吞掉后面真正合法的日期。
    pos = 0
    while True:
        m = _DATE_RE.search(stem, pos)
        if m is None:
            break
        if _in_hash(stem, m.start()):
            pos = m.end()
            continue
        value = _valid(
            int(m.group("y")),
            int(m.group("m")),
            int(m.group("d")),
            int(m.group("H") or 0),
            int(m.group("M") or 0),
            int(m.group("S") or 0),
        )
        if value is not None:
            return ParsedDate(value=value, has_time=m.group("H") is not None, matched=m.group(0))
        pos = m.start() + 1

    for m in _TS_RE.finditer(stem):
        if _in_hash(stem, m.start()):
            continue
        raw = m.group(1)
        stamps = int(raw) / (1000 if len(raw) == 13 else 1)
        try:
            value = datetime.fromtimestamp(stamps)
        except (OverflowError, OSError, ValueError):
            continue
        if MIN_YEAR <= value.year <= MAX_YEAR:
            value = value.replace(microsecond=0)
            return ParsedDate(value=value, has_time=True, matched=m.group(0), from_timestamp=True)

    return None


def guess_extension_name(path_name: str) -> str:
    """返回文件名主干，用于界面展示。"""
    return path_name.rsplit(".", 1)[0] if "." in path_name else path_name


__all__ = ["ParsedDate", "parse_filename", "MIN_YEAR", "MAX_YEAR"]
