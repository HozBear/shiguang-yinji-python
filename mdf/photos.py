"""图片拍摄日期的读取与写入（JPEG / WebP / PNG）。"""

from __future__ import annotations

import io
import os
import stat
import struct
import tempfile
import zlib
from datetime import datetime

import piexif

from . import heif

_DT_FORMATS = ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d %H:%M", "%Y-%m-%dT%H:%M:%S")
_EXIF_HEADER = b"Exif\x00\x00"
_PNG_SIG = b"\x89PNG\r\n\x1a\n"
# 扫描 EXIF 时只读文件头这么多字节就够（APP1 必须出现在图像数据之前）。
_HEAD_BYTES = 512 * 1024


def _text(raw: bytes | str) -> str:
    if isinstance(raw, bytes):
        raw = raw.decode("ascii", "ignore")
    return raw.strip().strip("\x00").strip()


def _empty_exif() -> dict:
    return {"0th": {}, "Exif": {}, "GPS": {}, "Interop": {}, "1st": {}, "thumbnail": None}


def _pick_time(exif: dict) -> datetime | None:
    for ifd, tag in (
        (exif.get("Exif") or {}, piexif.ExifIFD.DateTimeOriginal),
        (exif.get("Exif") or {}, piexif.ExifIFD.DateTimeDigitized),
        (exif.get("0th") or {}, piexif.ImageIFD.DateTime),
    ):
        raw = ifd.get(tag)
        if not raw:
            continue
        value = _text(raw)
        for fmt in _DT_FORMATS:
            try:
                return datetime.strptime(value, fmt)
            except ValueError:
                continue
    return None


def _fill_time(exif: dict, value: datetime) -> dict:
    text = value.strftime("%Y:%m:%d %H:%M:%S").encode("ascii")
    for key in ("0th", "Exif", "GPS", "Interop", "1st"):
        exif.setdefault(key, {})
    exif.setdefault("thumbnail", None)
    exif["0th"][piexif.ImageIFD.DateTime] = text
    exif["Exif"][piexif.ExifIFD.DateTimeOriginal] = text
    exif["Exif"][piexif.ExifIFD.DateTimeDigitized] = text
    # 旧版可能残留的亚秒信息会与目标时间冲突，一并清除。
    for tag in (
        piexif.ExifIFD.SubSecTime,
        piexif.ExifIFD.SubSecTimeOriginal,
        piexif.ExifIFD.SubSecTimeDigitized,
    ):
        exif["Exif"].pop(tag, None)
    return exif


def _is_png(path: str) -> bool:
    return kind_of(path) == "png"


_HEIF_BRANDS = {
    b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"avif", b"avis",
}


def kind_of(path: str) -> str:
    """按文件头判断真实格式，避免扩展名与实际内容不一致导致写坏/报错。"""
    try:
        with open(path, "rb") as fp:
            head = fp.read(32)
    except OSError:
        return "unknown"
    if head[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if head[:8] == _PNG_SIG:
        return "png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[4:8] == b"ftyp" and head[8:12] in _HEIF_BRANDS:
        return "heif"
    return "unknown"


def _jpeg_head_exif(path: str) -> tuple[bytes | None, bool]:
    """只读文件头解析 APP1/EXIF，避免把几 MB 的整张图读进内存。

    返回 (TIFF 数据, 是否已扫到图像数据)；第二项为真说明确实没有 EXIF。
    """
    try:
        with open(path, "rb") as fp:
            head = fp.read(_HEAD_BYTES)
    except OSError:
        return None, True
    if head[:2] != b"\xff\xd8":
        return None, False
    pos = 2
    total = len(head)
    while pos + 4 <= total:
        if head[pos] != 0xFF:
            return None, False
        marker = head[pos + 1]
        if marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        if marker in (0xDA, 0xD9):
            return None, True  # 已经到图像数据，后面不会再有 EXIF
        seg_len = struct.unpack(">H", head[pos + 2:pos + 4])[0]
        if seg_len < 2:
            return None, False
        if marker == 0xE1 and head[pos + 4:pos + 10] == _EXIF_HEADER:
            return head[pos + 10:pos + 2 + seg_len], True
        pos += 2 + seg_len
    return None, False


def _png_head_exif(path: str) -> bytes | None:
    """按块顺序读到 IDAT 为止，不加载整张 PNG。"""
    try:
        with open(path, "rb") as fp:
            if fp.read(8) != _PNG_SIG:
                raise ValueError("not png")
            while True:
                raw = fp.read(8)
                if len(raw) < 8:
                    return None
                length = struct.unpack(">I", raw[:4])[0]
                ctype = raw[4:8]
                if ctype == b"eXIf":
                    return fp.read(length)
                if ctype == b"IDAT":
                    return None
                fp.seek(length + 4, 1)
    except (OSError, ValueError):
        return None


def read_shot_time(path: str) -> datetime | None:
    """读取拍摄时间；优先 DateTimeOriginal。"""
    kind = kind_of(path)

    if kind == "heif":
        # 不吞异常：缺少 ExifTool 或读取失败时，让界面显示具体原因而不是“(无)”。
        return heif.read_shot_time(path)

    if kind == "jpeg":
        tiff, complete = _jpeg_head_exif(path)
        if tiff:
            try:
                return _pick_time(piexif.load(_EXIF_HEADER + tiff))
            except Exception:
                pass
        elif complete:
            return None

    if kind == "png":
        try:
            tiff = _png_head_exif(path)
            if not tiff:
                return None
            return _pick_time(piexif.load(_EXIF_HEADER + tiff))
        except Exception:
            return None

    try:
        exif = piexif.load(path)
    except Exception:
        return None
    return _pick_time(exif)


def read_many(paths: list[str], on_each=None, stop=None) -> dict[str, tuple[datetime | None, str]]:
    """批量读取照片拍摄时间，返回 {路径: (时间, 错误说明)}。

    HEIC/HEIF 会合并成一次 ExifTool 调用，其余格式逐个解析文件头。
    """
    results: dict[str, tuple[datetime | None, str]] = {}
    heif_paths: list[str] = []
    for path in paths:
        if stop is not None and stop.is_set():
            break
        if kind_of(path) == "heif":
            heif_paths.append(path)
            continue
        try:
            results[path] = (read_shot_time(path), "")
        except Exception as exc:
            results[path] = (None, f"读取失败：{exc}")
        if on_each is not None:
            on_each(path)

    if heif_paths and not (stop is not None and stop.is_set()):
        # 先尝试原生解析（不启动进程），解析不到的文件再交给 ExifTool 批量读，
        # 以覆盖日期只存在于 XMP / Apple Keys 的情况。
        unresolved: list[str] = []
        for path in heif_paths:
            if stop is not None and stop.is_set():
                break
            value, settled = heif.native_probe(path)
            if value is not None:
                results[path] = (value, "")
                if on_each is not None:
                    on_each(path)
            elif settled:
                # 容器里没有 Exif，确实没有拍摄时间，不必再启动 ExifTool
                results[path] = (None, "")
                if on_each is not None:
                    on_each(path)
            else:
                unresolved.append(path)
        if unresolved:
            results.update(heif.read_many(unresolved, on_each=on_each, stop=stop))
    return results


def write_shot_time(path: str, value: datetime) -> None:
    """写入 DateTimeOriginal / DateTimeDigitized / DateTime，保留其它 EXIF 信息。"""
    kind = kind_of(path)
    if kind == "heif":
        heif.write_shot_time(path, value)
        return

    with open(path, "rb") as fp:
        data = fp.read()

    expected = value.strftime("%Y:%m:%d %H:%M:%S")
    if kind == "png":
        payload = _write_png_bytes(data, value)
    elif kind in ("jpeg", "webp"):
        payload = _write_jpeg_bytes(data, value)
    else:
        raise ValueError("无法识别的文件格式（内容不是 JPEG/PNG/WebP/HEIC）")

    if kind == "png":
        tiff = _png_get_exif(payload)
        actual = _text((piexif.load(_EXIF_HEADER + tiff)["Exif"] or {}).get(piexif.ExifIFD.DateTimeOriginal, b"")) if tiff else ""
    else:
        actual = _text((piexif.load(payload)["Exif"] or {}).get(piexif.ExifIFD.DateTimeOriginal, b""))
    if actual != expected:
        raise ValueError("写入后校验失败")

    _atomic_write(path, payload)


def _write_jpeg_bytes(data: bytes, value: datetime) -> bytes:
    try:
        exif = piexif.load(data)
    except Exception:
        exif = _empty_exif()
    exif = _fill_time(exif, value)

    out = io.BytesIO()
    try:
        piexif.insert(piexif.dump(exif), data, out)
    except piexif.InvalidImageDataError:
        raise ValueError("文件不是有效的 JPEG / WebP 图像")
    return out.getvalue()


def _write_png_bytes(data: bytes, value: datetime) -> bytes:
    tiff = _png_get_exif(data)
    try:
        exif = piexif.load(_EXIF_HEADER + tiff) if tiff else _empty_exif()
    except Exception:
        exif = _empty_exif()
    exif = _fill_time(exif, value)
    return _png_with_exif(data, piexif.dump(exif)[len(_EXIF_HEADER):])


# ---------- PNG 分块 ----------


def _iter_png_chunks(data: bytes):
    """产出 (类型, 数据起, 数据止, 块起, 块止)。"""
    if not data.startswith(_PNG_SIG):
        raise ValueError("文件不是有效的 PNG 图像")
    pos = len(_PNG_SIG)
    total = len(data)
    while pos + 12 <= total:
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        start = pos + 8
        end = start + length
        if end + 4 > total:
            return
        yield ctype, start, end, pos, end + 4
        pos = end + 4


def _png_get_exif(data: bytes) -> bytes | None:
    try:
        for ctype, start, end, _chunk_start, _chunk_end in _iter_png_chunks(data):
            if ctype == b"eXIf":
                return data[start:end]
    except ValueError:
        return None
    return None


def _png_with_exif(data: bytes, tiff: bytes) -> bytes:
    body = b"eXIf" + tiff
    chunk = struct.pack(">I", len(tiff)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    first_idat = None
    for ctype, _start, _end, chunk_start, chunk_end in _iter_png_chunks(data):
        if ctype == b"eXIf":
            return data[:chunk_start] + chunk + data[chunk_end:]
        if ctype == b"IDAT" and first_idat is None:
            first_idat = chunk_start
    if first_idat is None:
        raise ValueError("PNG 文件缺少图像数据")
    return data[:first_idat] + chunk + data[first_idat:]


def _atomic_write(path: str, data: bytes) -> None:
    directory = os.path.dirname(os.path.abspath(path)) or "."
    original = os.stat(path)
    fd, tmp = tempfile.mkstemp(prefix=".mdf_", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as fp:
            fp.write(data)
            fp.flush()
            os.fsync(fp.fileno())
        os.chmod(tmp, stat.S_IMODE(original.st_mode))
        os.utime(tmp, (original.st_atime, original.st_mtime))
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_many(items: list[tuple[str, datetime]], on_each=None, stop=None) -> dict[str, str]:
    """批量写入拍摄时间，返回 {路径: 错误说明}。

    HEIC/HEIF 合并成一次 ExifTool 写入 + 一次批量校验；其余格式逐个写入。
    """
    errors: dict[str, str] = {}
    heif_items: list[tuple[str, datetime]] = []
    for path, value in items:
        if stop is not None and stop.is_set():
            break
        if kind_of(path) == "heif":
            heif_items.append((path, value))
            continue
        try:
            write_shot_time(path, value)
        except Exception as exc:
            errors[path] = str(exc)
        if on_each is not None:
            on_each(path)

    if heif_items and not (stop is not None and stop.is_set()):
        errors.update(heif.write_many(heif_items, on_each=on_each, stop=stop))
    return errors


__all__ = ["read_many", "read_shot_time", "write_many", "write_shot_time"]
