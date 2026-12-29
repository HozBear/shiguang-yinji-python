"""扫描与批量写入逻辑。"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from datetime import datetime

from . import photos, videos
from .dates import ParsedDate, parse_filename

PHOTO_EXTS = {".jpg", ".jpeg", ".jpe", ".jfif", ".webp", ".png", ".heic", ".heif", ".avif"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".3gp", ".3g2"}
SUPPORTED_EXTS = PHOTO_EXTS | VIDEO_EXTS
# 常见但暂不支持的媒体格式，扫描时列出来让用户知道为什么被跳过。
OTHER_MEDIA_EXTS = {
    ".tif", ".tiff", ".bmp", ".gif", ".psd", ".dng", ".cr2", ".nef", ".arw",
    ".avi", ".mkv", ".wmv", ".flv", ".webm", ".ts", ".mts", ".m2ts", ".rmvb", ".mpg", ".mpeg",
}
SCAN_EXTS = SUPPORTED_EXTS | OTHER_MEDIA_EXTS

KIND_PHOTO = "照片"
KIND_VIDEO = "视频"
KIND_OTHER = "其它"

ST_PENDING = "可写入"
ST_SAME = "已是目标日期"
ST_HAS_TIME = "已有拍摄时间"
ST_NO_DATE = "文件名无日期"
ST_UNSUPPORTED = "不支持的格式"
ST_WRITTEN = "已写入"
ST_OVERWRITTEN = "已覆盖"
ST_SKIPPED = "跳过"
ST_FAILED = "失败"


@dataclass
class Item:
    path: str
    name: str
    ext: str
    parsed: ParsedDate | None
    current: datetime | None = None
    watermark: datetime | None = None
    ignored: bool = False
    status: str = ST_PENDING
    detail: str = ""

    @property
    def kind(self) -> str:
        if self.ext in PHOTO_EXTS:
            return KIND_PHOTO
        if self.ext in VIDEO_EXTS:
            return KIND_VIDEO
        return KIND_OTHER

    @property
    def parsed_text(self) -> str:
        return self.parsed.value.strftime("%Y-%m-%d %H:%M:%S") if self.parsed else ""

    @property
    def watermark_text(self) -> str:
        if self.watermark is None:
            return ""
        return self.watermark.strftime("%Y-%m-%d %H:%M:%S")

    @property
    def target(self) -> datetime | None:
        """写入时采用的时间：识别到水印就用它，否则用文件名日期。"""
        if self.watermark is not None:
            return self.watermark
        return self.parsed.value if self.parsed else None

    def target_for(self, source: str = "auto") -> datetime | None:
        """按指定来源取写入值：file=文件名日期，watermark=水印时间，auto=自动。"""
        if source == "file":
            return self.parsed.value if self.parsed else None
        if source == "watermark":
            return self.watermark
        return self.target

    @property
    def current_text(self) -> str:
        if self.current is None:
            return "（无）"
        return self.current.strftime("%Y-%m-%d %H:%M:%S")


def iter_files(folder: str, recursive: bool):
    if recursive:
        for root, _dirs, names in os.walk(folder):
            for name in names:
                yield os.path.join(root, name)
    else:
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.is_file():
                    yield entry.path


def scan_file(path: str) -> Item:
    name = os.path.basename(path)
    ext = os.path.splitext(name)[1].lower()
    item = Item(path=path, name=name, ext=ext, parsed=parse_filename(name))

    if ext not in SUPPORTED_EXTS:
        item.status = ST_UNSUPPORTED
        item.detail = "暂不支持该格式（支持 JPEG/WebP/PNG/HEIC 照片与 MP4/MOV 等视频）"
        return item
    if item.parsed is None:
        item.status = ST_NO_DATE
        return item

    try:
        item.current = photos.read_shot_time(path) if ext in PHOTO_EXTS else videos.read_shot_time(path)
    except Exception as exc:  # 损坏文件等
        item.current = None
        item.detail = f"读取失败：{exc}"

    item.status = ST_PENDING
    if item.current is not None:
        item.status = ST_SAME if item.current == item.parsed.value else ST_HAS_TIME
    return item


def _finish(item: Item, current: datetime | None, detail: str = "") -> Item:
    item.current = current
    if detail:
        item.detail = detail
    target = item.target
    if target is None:
        item.status = ST_NO_DATE
        return item
    item.status = ST_PENDING
    if current is not None:
        item.status = ST_SAME if current == target else ST_HAS_TIME
        if item.status == ST_HAS_TIME and item.parsed is not None and item.parsed.from_timestamp:
            item.detail = "时间戳命名（微信等），现有拍摄时间不一致，未覆盖"
    return item


def scan(folder: str, recursive: bool, stop: threading.Event | None = None, progress=None) -> list[Item]:
    paths = [p for p in iter_files(folder, recursive) if os.path.splitext(p)[1].lower() in SCAN_EXTS]
    total = len(paths)

    items: list[Item] = []
    todo: list[Item] = []
    for path in paths:
        name = os.path.basename(path)
        ext = os.path.splitext(name)[1].lower()
        item = Item(path=path, name=name, ext=ext, parsed=parse_filename(name))
        if ext not in SUPPORTED_EXTS:
            item.status = ST_UNSUPPORTED
            item.detail = "暂不支持该格式（支持 JPEG/WebP/PNG/HEIC 照片与 MP4/MOV 等视频）"
        else:
            # 文件名没有日期也要读元数据：界面要显示现状，水印写入时也要据此避让
            todo.append(item)
        items.append(item)

    # 照片批量读取（HEIC 合并成少数几次 ExifTool 调用、JPEG/PNG 只读文件头），
    # 视频逐个解析（本身只需读几个字节），整体比“每个文件一次进程”快一个量级。
    photo_items = [i for i in todo if i.ext in PHOTO_EXTS]
    done = 0

    def note(_path: str) -> None:
        nonlocal done
        done += 1
        if progress is not None:
            progress(done, total, "")

    results = photos.read_many([i.path for i in photo_items], on_each=note, stop=stop) if photo_items else {}
    for item in todo:
        if stop is not None and stop.is_set():
            break
        if item.ext in PHOTO_EXTS:
            current, detail = results.get(item.path, (None, ""))
            _finish(item, current, detail)
        else:
            try:
                _finish(item, videos.read_shot_time(item.path))
            except Exception as exc:  # 损坏文件等
                _finish(item, None, f"读取失败：{exc}")
            note(item.path)

    if progress is not None and done < total:
        progress(total, total, "")
    return items


def apply_items(
    items: list[Item],
    overwrite: bool,
    touch_file_time: bool,
    stop: threading.Event | None = None,
    progress=None,
    on_item=None,
    source: str = "auto",
) -> None:
    """把文件名日期 / 水印时间写入拍摄时间，就地更新 item 的状态。

    source: "file" 只用文件名日期，"watermark" 只用水印时间，"auto" 水印优先。
    """
    pending = [
        i for i in items
        if i.ext in SUPPORTED_EXTS
        and not i.ignored
        and i.status not in (ST_WRITTEN, ST_OVERWRITTEN)
        and i.target_for(source) is not None
    ]
    total = len(pending)
    done = 0

    def tick(item: Item) -> None:
        nonlocal done
        done += 1
        if progress is not None:
            progress(done, total, item.name)
        if on_item is not None:
            on_item(item)

    todo: list[Item] = []
    for item in pending:
        target = item.target_for(source)
        if item.current == target:
            item.status = ST_SKIPPED
            item.detail = "拍摄时间已一致"
        elif item.current is not None and not overwrite:
            item.status = ST_SKIPPED
            item.detail = "已有拍摄时间，未覆盖"
        else:
            todo.append(item)
            continue
        tick(item)

    def mark_written(item: Item) -> None:
        item.status = ST_OVERWRITTEN if item.current else ST_WRITTEN
        target = item.target_for(source)
        notes = []
        if source == "watermark":
            notes.append("按图片水印时间写入")
        elif source == "auto" and item.watermark is not None:
            notes.append("按图片水印时间写入")
        if item.ext == ".png":
            notes.append("PNG 写入 eXIf 块，资源管理器可能不显示")
        elif item.ext in (".heic", ".heif", ".avif"):
            notes.append("HEIC/HEIF 由 ExifTool 写入")
        item.detail = "；".join(notes)
        item.current = target
        if touch_file_time:
            try:
                _touch(item.path, target)
            except OSError as exc:
                item.detail = f"修改文件时间失败：{exc}"

    # 照片批量处理：HEIC 全部合并成一次写入 + 一次校验，其余按文件头快速写入。
    photo_todo = [i for i in todo if i.ext in PHOTO_EXTS]
    if photo_todo and not (stop is not None and stop.is_set()):
        errors = photos.write_many(
            [(i.path, i.target_for(source)) for i in photo_todo],
            stop=stop,
        )
        for item in photo_todo:
            error = errors.get(item.path)
            if error:
                item.status = ST_FAILED
                item.detail = error
            else:
                mark_written(item)
            tick(item)

    for item in todo:
        if item.ext in PHOTO_EXTS:
            continue
        if stop is not None and stop.is_set():
            break
        try:
            videos.write_shot_time(item.path, item.target_for(source))
            mark_written(item)
        except Exception as exc:
            item.status = ST_FAILED
            item.detail = str(exc)
        tick(item)


def _touch(path: str, value: datetime) -> None:
    stamp = value.timestamp()
    try:
        os.utime(path, (stamp, stamp))
    except OSError:
        pass


def recheck(item: Item) -> None:
    """根据“最终要写入的时间”重算状态。"""
    target = item.target
    if target is None:
        item.status = ST_NO_DATE
        item.detail = ""
    elif item.current is None:
        item.status = ST_PENDING
        item.detail = "按水印时间写入" if item.watermark is not None else ""
    elif item.current == target:
        item.status = ST_SAME
        item.detail = ""
    else:
        item.status = ST_HAS_TIME
        if item.watermark is not None:
            item.detail = "水印时间与现有拍摄时间不一致"
        elif item.parsed is not None and item.parsed.from_timestamp:
            item.detail = "时间戳命名（微信等），现有拍摄时间不一致，未覆盖"
        else:
            item.detail = ""


def ocr_items(items: list[Item], stop: threading.Event | None = None, progress=None, on_item=None) -> tuple[int, int]:
    """对照片 / 视频做水印 OCR，返回 (识别到时间的数量, 处理数量)。"""
    from . import watermark

    targets = [
        item for item in items
        if item.kind in (KIND_PHOTO, KIND_VIDEO)
        and not item.ignored
        and item.watermark is None  # 已识别过的跳过，停止后再点可继续
        and item.status not in (ST_UNSUPPORTED, ST_WRITTEN, ST_OVERWRITTEN)
    ]
    total = len(targets)
    found = 0
    for index, item in enumerate(targets, 1):
        if stop is not None and stop.is_set():
            break
        item.watermark = None
        try:
            value = watermark.read_watermark(item.path)
            if value is not None:
                item.watermark = value
                found += 1
                recheck(item)
            else:
                recheck(item)
        except Exception as exc:  # OCR 组件缺失、图片损坏等
            item.detail = f"水印识别失败：{exc}"
        if progress is not None:
            label = item.name if item.kind == KIND_PHOTO else f"{item.name}（视频抽帧）"
            progress(index, total, label)
        if on_item is not None:
            on_item(item)
    return found, total


def summarize(items: list[Item]) -> dict[str, int]:
    counts = {"total": len(items), "write": 0, "same": 0, "has": 0, "done": 0, "skip": 0, "fail": 0}
    for item in items:
        if item.status == ST_PENDING:
            counts["write"] += 1
        elif item.status == ST_SAME:
            counts["same"] += 1
        elif item.status == ST_HAS_TIME:
            counts["has"] += 1
        elif item.status in (ST_WRITTEN, ST_OVERWRITTEN):
            counts["done"] += 1
        elif item.status == ST_FAILED:
            counts["fail"] += 1
        else:
            counts["skip"] += 1
    return counts


__all__ = [
    "Item",
    "scan",
    "scan_file",
    "apply_items",
    "ocr_items",
    "recheck",
    "summarize",
    "PHOTO_EXTS",
    "VIDEO_EXTS",
    "SUPPORTED_EXTS",
    "ST_PENDING",
    "ST_SAME",
    "ST_HAS_TIME",
    "ST_NO_DATE",
    "ST_UNSUPPORTED",
    "ST_WRITTEN",
    "ST_OVERWRITTEN",
    "ST_SKIPPED",
    "ST_FAILED",
]
