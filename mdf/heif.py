"""通过 ExifTool 处理 HEIC / HEIF / AVIF 等 HEIF 容器的拍摄时间。"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
from datetime import datetime
from functools import lru_cache

HEIF_EXTS = {".heic", ".heif", ".avif"}

# HEIC 的拍摄时间可能只存在于 EXIF、XMP 或 Apple 的 Keys 元数据中，
# 不同来源（相机直出 / iPhone / 转换工具）落点不一样，按标签名优先级逐个取。
_TAG_PRIORITY = (
    "datetimeoriginal",
    "createdate",
    "datecreated",
    "creationdate",
    "datetimedigitized",
    "modifydate",
)
_GROUP_PRIORITY = ("exififd", "ifd0", "ifd1", "exif", "xmp-xmp", "xmp-photoshop", "keys", "quicktime")
_SKIP_GROUPS = {"system", "file", "exiftool", "composite"}
_SKIP_TAGS = {"duration", "mediaduration", "trackduration", "timezone", "timezoneoffset"}

_DT_RE = re.compile(
    r"^\s*(\d{4})[:\-/](\d{2})[:\-/](\d{2})[ T](\d{2})[:.](\d{2})(?:[:.](\d{2}))?"
)


@lru_cache(maxsize=1)
def _tool() -> str | None:
    exe_name = "exiftool.exe" if sys.platform == "win32" else "exiftool"
    candidates = []
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        candidates.append(os.path.join(bundle, "exiftool", exe_name))
    project = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates.append(os.path.join(project, "third_party", "exiftool", exe_name))
    for path in candidates:
        if os.path.isfile(path):
            return path
    return shutil.which("exiftool")


def available() -> bool:
    return _tool() is not None


def _run(args: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    tool = _tool()
    if tool is None:
        raise RuntimeError("缺少 ExifTool 组件（third_party/exiftool）")
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW，避免弹出控制台
    return subprocess.run(
        [tool, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        **kwargs,
    )


def _parse_dt(raw: object) -> datetime | None:
    text = str(raw or "").strip()
    if not text or text.startswith("0000"):
        return None
    match = _DT_RE.match(text)
    if not match:
        return None
    year, month, day, hour, minute, second = (
        int(part) if part is not None else 0 for part in match.groups()
    )
    try:
        return datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None


def _extract_time(info: dict) -> datetime | None:
    candidates = []
    for key, raw in info.items():
        group, _, name = key.rpartition(":")
        group = group.lower()
        name = name.lower() or key.lower()
        if group in _SKIP_GROUPS or name in _SKIP_TAGS:
            continue
        if name in _TAG_PRIORITY:
            rank = _TAG_PRIORITY.index(name)
        elif "date" in name or "time" in name:
            rank = len(_TAG_PRIORITY)  # 兜底：其它任何日期/时间标签
        else:
            continue
        group_rank = _GROUP_PRIORITY.index(group) if group in _GROUP_PRIORITY else len(_GROUP_PRIORITY)
        candidates.append((rank, group_rank, raw))

    for _rank, _group_rank, raw in sorted(candidates, key=lambda item: item[:2]):
        value = _parse_dt(raw)
        if value is not None:
            return value
    return None


def _write_argfile(args: list[str]) -> str:
    """把参数写成 ExifTool 的 -@ 参数文件，绕开 Windows 命令行长度限制。"""
    fd, path = tempfile.mkstemp(prefix="mdf_args_", suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fp:
        for arg in args:
            fp.write(f"{arg}\n")
    return path


def _remove(path: str | None) -> None:
    if not path:
        return
    try:
        os.unlink(path)
    except OSError:
        pass


def _iter_boxes(fp, start: int, end: int):
    """遍历 ISO-BMFF 盒子，产出 (类型, 数据起点, 数据终点)。"""
    pos = start
    while pos + 8 <= end:
        fp.seek(pos)
        head = fp.read(8)
        if len(head) < 8:
            return
        size = int.from_bytes(head[:4], "big")
        kind = head[4:8]
        header = 8
        if size == 1:
            extra = fp.read(8)
            if len(extra) < 8:
                return
            size = int.from_bytes(extra, "big")
            header = 16
        elif size == 0:
            size = end - pos
        if size < header or pos + size > end:
            return
        yield kind, pos + header, pos + size
        pos += size


def _exif_item_id(iinf: bytes) -> int | None:
    version = iinf[0]
    pos = 4
    if version == 0:
        count = int.from_bytes(iinf[pos:pos + 2], "big")
        pos += 2
    else:
        count = int.from_bytes(iinf[pos:pos + 4], "big")
        pos += 4
    for _ in range(count):
        if pos + 8 > len(iinf):
            break
        size = int.from_bytes(iinf[pos:pos + 4], "big")
        kind = iinf[pos + 4:pos + 8]
        if size < 8:
            break
        if kind == b"infe":
            body = iinf[pos + 8:pos + size]
            if body:
                body_version = body[0]
                cursor = 4
                if body_version >= 3:
                    item_id = int.from_bytes(body[cursor:cursor + 4], "big")
                    cursor += 4
                else:
                    item_id = int.from_bytes(body[cursor:cursor + 2], "big")
                    cursor += 2
                if body[cursor + 2:cursor + 6] == b"Exif":
                    return item_id
        pos += size
    return None


def _item_location(iloc: bytes, item_id: int) -> tuple[int, int] | None:
    version = iloc[0]
    pos = 4
    offset_size = iloc[pos] >> 4
    length_size = iloc[pos] & 0x0F
    base_size = iloc[pos + 1] >> 4
    index_size = (iloc[pos + 1] & 0x0F) if version in (1, 2) else 0
    pos += 2
    if version < 2:
        count = int.from_bytes(iloc[pos:pos + 2], "big")
        pos += 2
    else:
        count = int.from_bytes(iloc[pos:pos + 4], "big")
        pos += 4
    for _ in range(count):
        if pos + 4 > len(iloc):
            return None
        if version == 2:
            current_id = int.from_bytes(iloc[pos:pos + 4], "big")
            pos += 4
        else:
            current_id = int.from_bytes(iloc[pos:pos + 2], "big")
            pos += 2
        if version in (1, 2):
            pos += 2  # construction_method + reserved
        pos += 2  # data_reference_index
        base = int.from_bytes(iloc[pos:pos + base_size], "big") if base_size else 0
        pos += base_size
        if pos + 2 > len(iloc):
            return None
        extent_count = int.from_bytes(iloc[pos:pos + 2], "big")
        pos += 2
        first = None
        for _extent in range(extent_count):
            if index_size and version in (1, 2):
                pos += index_size
            extent_offset = int.from_bytes(iloc[pos:pos + offset_size], "big") if offset_size else 0
            pos += offset_size
            extent_length = int.from_bytes(iloc[pos:pos + length_size], "big") if length_size else 0
            pos += length_size
            if first is None:
                first = (base + extent_offset, extent_length)
        if current_id == item_id:
            return first
    return None


def _heif_exif_payload(path: str) -> tuple[bytes | None, bool]:
    """返回 (Exif 数据, 文件里是否有 Exif 项)。

    第二个值为 False 表示容器里确实没有 Exif，不必再用 ExifTool 兜底。
    """
    with open(path, "rb") as fp:
        file_size = fp.seek(0, 2)
        for kind, start, end in _iter_boxes(fp, 0, file_size):
            if kind != b"meta":
                continue
            iinf = iloc = None
            for child, child_start, child_end in _iter_boxes(fp, start + 4, end):
                if child == b"iinf":
                    fp.seek(child_start)
                    iinf = fp.read(child_end - child_start)
                elif child == b"iloc":
                    fp.seek(child_start)
                    iloc = fp.read(child_end - child_start)
            if not iinf or not iloc:
                return None, False
            exif_id = _exif_item_id(iinf)
            if exif_id is None:
                return None, False
            location = _item_location(iloc, exif_id)
            if not location or location[1] <= 0:
                return None, True
            fp.seek(location[0])
            return fp.read(location[1]), True
    return None, False


_TIFF_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}


def _tiff_datetime(tiff: bytes) -> datetime | None:
    if len(tiff) < 8:
        return None
    if tiff[:2] == b"II":
        order = "little"
    elif tiff[:2] == b"MM":
        order = "big"
    else:
        return None

    def read_ifd(offset: int) -> dict[int, bytes]:
        tags: dict[int, bytes] = {}
        if offset + 2 > len(tiff):
            return tags
        count = int.from_bytes(tiff[offset:offset + 2], order)
        for index in range(count):
            entry = offset + 2 + index * 12
            if entry + 12 > len(tiff):
                break
            tag = int.from_bytes(tiff[entry:entry + 2], order)
            kind = int.from_bytes(tiff[entry + 2:entry + 4], order)
            number = int.from_bytes(tiff[entry + 4:entry + 8], order)
            total = number * _TIFF_SIZES.get(kind, 1)
            raw = tiff[entry + 8:entry + 12]
            if total <= 4:
                tags[tag] = raw[:total]
            else:
                value_offset = int.from_bytes(raw, order)
                tags[tag] = tiff[value_offset:value_offset + total]
        return tags

    ifd0 = read_ifd(int.from_bytes(tiff[4:8], order))
    candidates = []
    exif_pointer = ifd0.get(0x8769)
    if exif_pointer:
        exif = read_ifd(int.from_bytes(exif_pointer[:4], order))
        candidates.append(exif.get(0x9003))
        candidates.append(exif.get(0x9004))
    candidates.append(ifd0.get(0x0132))

    for raw in candidates:
        if not raw:
            continue
        text = raw.split(b"\x00")[0].decode("ascii", "ignore")
        value = _parse_dt(text)
        if value is not None:
            return value
    return None


def native_probe(path: str) -> tuple[datetime | None, bool]:
    """原生解析 HEIF 拍摄时间。

    返回 (时间, 结论是否确定)：文件里根本没有 Exif 时同样返回确定结论，
    此时无需再启动 ExifTool；只有“有 Exif 但读不出日期”才需要兜底。
    """
    try:
        payload, has_exif = _heif_exif_payload(path)
    except Exception:
        return None, False
    if payload is None:
        return None, not has_exif
    if len(payload) < 8:
        return None, False
    offset = int.from_bytes(payload[:4], "big")
    for skip in (4 + offset, 4):
        if skip + 8 <= len(payload) and payload[skip:skip + 2] in (b"II", b"MM"):
            value = _tiff_datetime(payload[skip:])
            if value is not None:
                return value, True
    return None, False


def native_read(path: str) -> datetime | None:
    """直接解析 HEIF 容器内的 Exif item，不启动 ExifTool；读不到返回 None。"""
    return native_probe(path)[0]


def _batch(paths: list[str]) -> dict[str, datetime | None]:
    """一次 ExifTool 调用读多个文件，避免每个 HEIC 都启动一次进程。"""
    argfile = None
    try:
        argfile = _write_argfile(["-j", "-a", "-G1", "-time:all", "-charset", "filename=UTF8", *paths])
        proc = _run(["-@", argfile])
    finally:
        _remove(argfile)
    out: dict[str, datetime | None] = {}
    text = (proc.stdout or "").lstrip()
    if text.startswith("["):
        try:
            data = json.loads(text)
        except ValueError:
            data = []
        for info in data:
            src = info.get("SourceFile")
            if not src:
                continue
            out[os.path.normcase(os.path.abspath(src))] = _extract_time(info)
    return out


def read_many(
    paths: list[str],
    on_each=None,
    stop: threading.Event | None = None,
    chunk: int = 500,
) -> dict[str, tuple[datetime | None, str]]:
    """批量读取 HEIF 拍摄时间，返回 {路径: (时间, 错误说明)}。"""
    results: dict[str, tuple[datetime | None, str]] = {}
    for start in range(0, len(paths), chunk):
        if stop is not None and stop.is_set():
            break
        group = paths[start:start + chunk]
        try:
            found = _batch(group)
        except Exception:
            found = {}
        for path in group:
            key = os.path.normcase(os.path.abspath(path))
            if key in found:
                results[path] = (found[key], "")
            else:
                # 批量里没拿到结果的文件单独重试，以便给出具体错误
                try:
                    results[path] = (read_shot_time(path), "")
                except Exception as exc:
                    results[path] = (None, f"读取失败：{exc}")
            if on_each is not None:
                on_each(path)
    return results


def read_shot_time(path: str) -> datetime | None:
    value = native_read(path)
    if value is not None:
        return value
    proc = _run(["-j", "-a", "-G1", "-time:all", "-charset", "filename=UTF8", path])
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        raise RuntimeError(f"ExifTool 读取失败：{detail[-1] if detail else f'返回码 {proc.returncode}'}")
    try:
        data = json.loads(proc.stdout or "[]")
    except ValueError:
        raise RuntimeError("ExifTool 输出无法解析")
    if not data:
        return None
    return _extract_time(data[0])


def _brand(path: str) -> bytes:
    try:
        with open(path, "rb") as fp:
            head = fp.read(12)
    except OSError:
        return b""
    return head[8:12]


def write_shot_time(path: str, value: datetime) -> None:
    """写入拍摄时间；扩展名与内容不符时先写到正确扩展名的临时文件再替换。"""
    suffix = ".avif" if _brand(path) in (b"avif", b"avis") else ".heic"
    if path.lower().endswith(suffix):
        _write_direct(path, value)
        return

    directory = os.path.dirname(os.path.abspath(path)) or "."
    original = os.stat(path)
    fd, tmp = tempfile.mkstemp(prefix=".mdf_", suffix=suffix, dir=directory)
    os.close(fd)
    try:
        shutil.copyfile(path, tmp)
        _write_direct(tmp, value)
        os.chmod(tmp, stat.S_IMODE(original.st_mode))
        os.utime(tmp, (original.st_atime, original.st_mtime))
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _write_direct(path: str, value: datetime) -> None:
    text = value.strftime("%Y:%m:%d %H:%M:%S")
    proc = _run(
        [
            "-overwrite_original",
            "-P",
            "-q",
            "-q",
            "-charset",
            "filename=UTF8",
            f"-DateTimeOriginal={text}",
            f"-CreateDate={text}",
            f"-ModifyDate={text}",
            path,
        ]
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        raise ValueError(f"ExifTool 写入失败：{detail[-1] if detail else '未知错误'}")
    if read_shot_time(path) != value:
        raise ValueError("写入后校验失败")


def _cleanup_tmp(target: str, original: str) -> None:
    if target == original:
        return
    try:
        os.unlink(target)
    except OSError:
        pass


def write_many(
    items: list[tuple[str, datetime]],
    on_each=None,
    stop: threading.Event | None = None,
    chunk: int = 200,
) -> dict[str, str]:
    """批量写入 HEIC 拍摄时间：一次 ExifTool 写入 + 一次批量校验。

    返回 {原路径: 错误说明}；写入成功的文件不会出现在结果里。
    """
    errors: dict[str, str] = {}
    prepared: list[tuple[str, str, datetime, os.stat_result | None]] = []

    for path, value in items:
        kind = "avif" if _brand(path) in (b"avif", b"avis") else "heic"
        suffix = "." + kind
        if path.lower().endswith(suffix):
            prepared.append((path, path, value, None))
            continue
        try:
            original = os.stat(path)
            fd, tmp = tempfile.mkstemp(prefix=".mdf_", suffix=suffix, dir=os.path.dirname(os.path.abspath(path)) or ".")
            os.close(fd)
            shutil.copyfile(path, tmp)
            prepared.append((path, tmp, value, original))
        except OSError as exc:
            errors[path] = f"准备临时文件失败：{exc}"
            if on_each is not None:
                on_each(path)

    processed = 0
    for start in range(0, len(prepared), chunk):
        if stop is not None and stop.is_set():
            break
        group = prepared[start:start + chunk]
        # 不同文件要写不同的时间，ExifTool 命令行参数是“全局生效”的，
        # 因此用 -json= 导入每张图各自的日期（一次进程内完成）。
        records = []
        for _original, target, value, _stat in group:
            text = value.strftime("%Y:%m:%d %H:%M:%S")
            records.append(
                {
                    "SourceFile": os.path.abspath(target),
                    "DateTimeOriginal": text,
                    "CreateDate": text,
                    "ModifyDate": text,
                }
            )

        run_error = ""
        json_path = None
        argfile = None
        try:
            fd, json_path = tempfile.mkstemp(prefix="mdf_cmd_", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as fp:
                json.dump(records, fp)
            argfile = _write_argfile(
                [
                    f"-json={json_path}",
                    "-overwrite_original",
                    "-P",
                    "-q",
                    "-q",
                    "-charset",
                    "filename=UTF8",
                    *[record["SourceFile"] for record in records],
                ]
            )
            proc = _run(["-@", argfile])
            if proc.returncode != 0:
                lines = (proc.stderr or proc.stdout or "").strip().splitlines()
                run_error = f"ExifTool 写入失败：{lines[-1] if lines else '未知错误'}"
        except Exception as exc:
            run_error = f"ExifTool 写入失败：{exc}"
        finally:
            _remove(argfile)
            _remove(json_path)

        checks: dict[str, tuple[datetime | None, str]] = {}
        if not run_error:
            try:
                checks = read_many([target for _o, target, _v, _s in group], chunk=len(group))
            except Exception as exc:
                run_error = f"校验读取失败：{exc}"

        for original, target, value, original_stat in group:
            processed += 1
            if run_error:
                errors[original] = run_error
                _cleanup_tmp(target, original)
            else:
                current, read_error = checks.get(target, (None, ""))
                if current != value:
                    errors[original] = read_error or f"写入后校验失败（当前 {current or '无'}）"
                    _cleanup_tmp(target, original)
                elif target != original:
                    try:
                        os.chmod(target, stat.S_IMODE(original_stat.st_mode))
                        os.utime(target, (original_stat.st_atime, original_stat.st_mtime))
                        os.replace(target, original)
                    except OSError as exc:
                        errors[original] = f"替换原文件失败：{exc}"
                        _cleanup_tmp(target, original)
            if on_each is not None:
                on_each(original)

    # 被停止或来不及处理的文件：清掉临时副本，不写入。
    for original, target, _value, _stat in prepared[processed:]:
        _cleanup_tmp(target, original)
    return errors


__all__ = [
    "HEIF_EXTS",
    "available",
    "native_read",
    "native_probe",
    "read_many",
    "read_shot_time",
    "write_many",
    "write_shot_time",
]
