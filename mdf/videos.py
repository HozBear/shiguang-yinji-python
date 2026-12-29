"""视频拍摄日期的读取与写入（MP4 / MOV / M4V / 3GP 等 ISO BMFF 封装）。"""

from __future__ import annotations

import os
import struct
from datetime import datetime, timedelta, timezone

_MAC_EPOCH = datetime(1904, 1, 1, tzinfo=timezone.utc)
_CONTAINERS = {b"moov", b"trak", b"mdia"}
_TARGETS = {b"mvhd", b"tkhd", b"mdhd"}  # 均含 creation_time / modification_time
_UINT32_MAX = 0xFFFFFFFF


def _iter_boxes(fp, start: int, end: int):
    """遍历 [start, end) 范围内的 box，产出 (类型, 起始位置, 头部长度, 总长度)。"""
    pos = start
    while pos + 8 <= end:
        fp.seek(pos)
        header = fp.read(8)
        if len(header) < 8:
            return
        size, kind = struct.unpack(">I4s", header)
        head_len = 8
        if size == 1:
            ext = fp.read(8)
            if len(ext) < 8:
                return
            size = struct.unpack(">Q", ext)[0]
            head_len = 16
        elif size == 0:
            size = end - pos
        if size < head_len or pos + size > end:
            return
        yield kind, pos, head_len, size
        pos += size


def _find_time_fields(fp) -> list[tuple[int, int]]:
    """返回 [(creation 偏移, 字段字节数), ...]，覆盖 mvhd / tkhd / mdhd。"""
    fp.seek(0, os.SEEK_END)
    file_size = fp.tell()
    fields: list[tuple[int, int]] = []
    _walk(fp, 0, file_size, fields)
    return fields


def _walk(fp, start: int, end: int, out: list[tuple[int, int]], depth: int = 0) -> None:
    if depth > 4:
        return
    for kind, pos, head_len, size in _iter_boxes(fp, start, end):
        if kind in _TARGETS:
            _collect(fp, pos + head_len, size - head_len, out)
        elif kind in _CONTAINERS:
            _walk(fp, pos + head_len, pos + size, out, depth + 1)


def _collect(fp, payload: int, payload_size: int, out: list[tuple[int, int]]) -> None:
    if payload_size < 20:
        return
    fp.seek(payload)
    version = fp.read(1)[0]
    width = 8 if version == 1 else 4
    if payload_size < 4 + width:
        return
    out.append((payload + 4, width))


def _local_to_mac(value: datetime) -> int:
    aware = value.astimezone()  # 朴素时间按本机时区解释
    return int((aware.astimezone(timezone.utc) - _MAC_EPOCH).total_seconds())


def _mac_to_local(seconds: int) -> datetime:
    return (_MAC_EPOCH + timedelta(seconds=seconds)).astimezone().replace(tzinfo=None)


def read_shot_time(path: str) -> datetime | None:
    with open(path, "rb") as fp:
        fp.seek(0, os.SEEK_END)
        file_size = fp.tell()
        for kind, pos, head_len, size in _iter_boxes(fp, 0, file_size):
            if kind != b"moov":
                continue
            for sub_kind, sub_pos, sub_head, sub_size in _iter_boxes(fp, pos + head_len, pos + size):
                if sub_kind != b"mvhd":
                    continue
                payload = sub_pos + sub_head
                fp.seek(payload)
                version = fp.read(1)[0]
                fp.seek(payload + 4)
                if version == 1:
                    raw = fp.read(8)
                    seconds = struct.unpack(">Q", raw)[0] if len(raw) == 8 else 0
                else:
                    raw = fp.read(4)
                    seconds = struct.unpack(">I", raw)[0] if len(raw) == 4 else 0
                if seconds in (0, _UINT32_MAX) or seconds < 2_082_844_800:
                    return None
                try:
                    return _mac_to_local(seconds)
                except (OverflowError, OSError, ValueError):
                    return None
    return None


def write_shot_time(path: str, value: datetime) -> None:
    mac = _local_to_mac(value)
    if mac < 0:
        raise ValueError("日期早于 1904 年，无法写入视频")

    original = os.stat(path)
    with open(path, "r+b") as fp:
        fields = _find_time_fields(fp)
        if not fields:
            raise ValueError("未找到视频时间字段（mvhd/tkhd/mdhd）")

        for offset, width in fields:
            if width == 4 and mac > _UINT32_MAX:
                raise ValueError("该视频的时间字段为 32 位，无法写入 2040 年之后的日期")
            fp.seek(offset)
            fp.write(struct.pack(">Q" if width == 8 else ">I", mac))
            fp.seek(offset + width)
            fp.write(struct.pack(">Q" if width == 8 else ">I", mac))
        fp.flush()
        os.fsync(fp.fileno())

    check = read_shot_time(path)
    if check is None or abs((check - value).total_seconds()) > 1:
        raise ValueError("写入后校验失败")

    try:
        os.utime(path, (original.st_atime, original.st_mtime))
    except OSError:
        pass


__all__ = ["read_shot_time", "write_shot_time"]
