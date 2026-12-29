"""环境自检：确认 OCR、ExifTool、图片写入、视频解码能力是否正常。"""

from __future__ import annotations

import os
import tempfile
from datetime import datetime

from . import heif, photos, watermark

_SAMPLE_TIME = datetime(2025, 9, 5, 9, 29, 22)


def _check_exiftool() -> tuple[str, bool, str]:
    tool = heif._tool()
    if not tool:
        return "ExifTool", False, "未找到内置 ExifTool"
    try:
        proc = heif._run(["-ver"], timeout=30)
    except Exception as exc:
        return "ExifTool", False, f"无法运行：{exc}"
    version = (proc.stdout or "").strip()
    if proc.returncode != 0 or not version:
        return "ExifTool", False, "运行失败（返回码 %s）" % proc.returncode
    return "ExifTool", True, f"版本 {version}（HEIC/HEIF 读写）"


def _check_ocr() -> tuple[str, bool, str]:
    if not watermark.available():
        return "水印识别（OCR）", False, "缺少 rapidocr_onnxruntime 组件"
    engine = watermark._engine()
    if engine is None:
        return "水印识别（OCR）", False, "引擎加载失败"
    return "水印识别（OCR）", True, "引擎已加载，可离线识别"


def _check_heic_decode() -> tuple[str, bool, str]:
    try:
        import pillow_heif
    except Exception as exc:
        return "HEIC 解码", False, f"缺少 pillow-heif：{exc}"
    return "HEIC 解码", True, f"pillow-heif {getattr(pillow_heif, '__version__', '')}"


def _check_write() -> tuple[str, bool, str]:
    from PIL import Image

    failed = []
    try:
        with tempfile.TemporaryDirectory(prefix="mdf_check_") as workdir:
            for ext, fmt in ((".jpg", "JPEG"), (".png", "PNG"), (".webp", "WEBP")):
                path = os.path.join(workdir, f"check{ext}")
                try:
                    Image.new("RGB", (48, 32), (90, 110, 140)).save(path, fmt)
                    photos.write_shot_time(path, _SAMPLE_TIME)
                    if photos.read_shot_time(path) != _SAMPLE_TIME:
                        failed.append(f"{fmt} 回读不一致")
                except Exception as exc:
                    failed.append(f"{fmt} {exc}")
    except OSError as exc:
        return "图片写入", False, f"临时目录不可写：{exc}"
    if failed:
        return "图片写入", False, "；".join(failed)
    return "图片写入", True, "JPEG / PNG / WebP 写入并回读正常"


def _check_video_decode() -> tuple[str, bool, str]:
    """现场合成一小段视频再读帧，确认视频水印识别依赖的解码链可用。"""
    try:
        import cv2
        import numpy as np
    except Exception as exc:
        return "视频解码", False, f"缺少 OpenCV：{exc}"
    try:
        with tempfile.TemporaryDirectory(prefix="mdf_video_") as workdir:
            path = os.path.join(workdir, "check.mp4")
            writer = cv2.VideoWriter(
                path, cv2.VideoWriter_fourcc(*"mp4v"), 10, (64, 48)
            )
            if not writer.isOpened():
                return "视频解码", False, "无法创建测试视频（编码器不可用）"
            for _index in range(5):
                writer.write(np.full((48, 64, 3), 60, dtype=np.uint8))
            writer.release()

            capture = cv2.VideoCapture(path)
            try:
                if not capture.isOpened():
                    return "视频解码", False, "无法打开测试视频"
                ok, frame = capture.read()
                if not ok or frame is None:
                    return "视频解码", False, "读取帧失败"
            finally:
                capture.release()
    except OSError as exc:
        return "视频解码", False, f"临时目录不可写：{exc}"
    return "视频解码", True, f"OpenCV {cv2.__version__}，可抽帧识别视频水印"


def run_checks() -> list[tuple[str, bool, str]]:
    return [
        _check_exiftool(),
        _check_heic_decode(),
        _check_write(),
        _check_ocr(),
        _check_video_decode(),
    ]


__all__ = ["run_checks"]
