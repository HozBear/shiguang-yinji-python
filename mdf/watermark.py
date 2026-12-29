"""识别照片里的时间水印（OCR）。

用于微信、水印相机、老相机烧录日期等“时间只出现在画面上”的照片：
把图片 OCR 出文字块，按阅读顺序找出日期（可带时间），供界面展示、确认后写入。
"""

from __future__ import annotations

import re
from datetime import datetime
from functools import lru_cache
from typing import Iterable

MAX_SIDE = 1440  # 识别前把长边缩到这个尺寸，兼顾速度与文字可读性

HEIF_EXTS = {".heic", ".heif", ".avif"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".3gp", ".3g2"}

# 日期：2025-09-05 / 2025.09.05 / 2025/09/05 / 2025年9月5日 / 20250905
_DATE_PATTERNS = (
    re.compile(r"(20\d{2})\s*[年.\-/]\s*(\d{1,2})\s*[月.\-/]\s*(\d{1,2})\s*日?"),
    re.compile(r"(?<!\d)(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)"),
)
# 时间：09:29 / 09:29:22（OCR 常把英文冒号识别成全角冒号）
_TIME_RE = re.compile(r"(?<!\d)([01]?\d|2[0-3])\s*[:：]\s*([0-5]\d)(?:\s*[:：]\s*([0-5]\d))?(?!\d)")

_FULLWIDTH = str.maketrans(
    "０１２３４５６７８９：．／－　", "0123456789:./- "
)


@lru_cache(maxsize=1)
def _models() -> dict[str, str]:
    """优先使用源码 / 打包目录里的模型，缺失时返回空（用依赖包自带模型）。"""
    import os
    import sys

    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    folder = os.path.join(base, "rapidocr_models")
    if not os.path.isdir(folder):
        folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "third_party", "rapidocr_models")
    names = {
        "det_model_path": "ch_PP-OCRv4_det_infer.onnx",
        "rec_model_path": "ch_PP-OCRv4_rec_infer.onnx",
        "cls_model_path": "ch_ppocr_mobile_v2.0_cls_infer.onnx",
    }
    paths = {key: os.path.join(folder, name) for key, name in names.items()}
    if all(os.path.isfile(path) for path in paths.values()):
        return paths
    return {}


@lru_cache(maxsize=1)
def _engine():
    """惰性创建 OCR 引擎；缺少组件时返回 None。"""
    try:
        from rapidocr_onnxruntime import RapidOCR
    except Exception:
        return None
    models = _models()
    try:
        return RapidOCR(**models) if models else RapidOCR()
    except TypeError:  # 旧版本不支持显式模型路径
        try:
            return RapidOCR()
        except Exception:
            return None
    except Exception:
        return None


def available() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
    except Exception:
        return False
    return True


def _load_image(path: str):
    from PIL import Image, ImageOps

    if path.lower().endswith((".heic", ".heif", ".avif")):
        try:
            import pillow_heif

            pillow_heif.register_heif_opener()
        except Exception as exc:  # 缺少 HEIC 解码组件
            raise RuntimeError(f"缺少 HEIC 解码组件：{exc}") from exc
    image = Image.open(path)
    image = ImageOps.exif_transpose(image)  # 水印方向按“看得到的方向”为准
    return image.convert("RGB")


def _read_order(tokens: list[tuple[str, list]]) -> list[str]:
    """按从上到下、从左到右排文字块，同一行内保持横向顺序。"""
    rows: list[list[tuple[float, float, str]]] = []
    for text, box in tokens:
        ys = [point[1] for point in box]
        xs = [point[0] for point in box]
        center_y = sum(ys) / len(ys)
        height = max(ys) - min(ys) or 1
        for row in rows:
            if abs(row[0][0] - center_y) <= height / 2:
                row.append((center_y, min(xs), text))
                break
        else:
            rows.append([(center_y, min(xs), text)])
    rows.sort(key=lambda row: row[0][0])
    ordered = []
    for row in rows:
        ordered.extend(text for _y, _x, text in sorted(row, key=lambda item: item[1]))
    return ordered


def _to_datetime(texts: Iterable[str]) -> datetime | None:
    texts = [text.translate(_FULLWIDTH) for text in texts if text]
    for index, text in enumerate(texts):
        for pattern in _DATE_PATTERNS:
            match = pattern.search(text)
            if match is None:
                continue
            year, month, day = (int(part) for part in match.groups())
            if not 1970 <= year <= 2100:
                continue
            try:
                base = datetime(year, month, day)
            except ValueError:
                continue
            # 时间一般紧跟在日期后面（同一文字块或相邻一行）
            neighbours = [text[match.end():], text[:match.start()]]
            if index + 1 < len(texts):
                neighbours.append(texts[index + 1])
            if index > 0:
                neighbours.append(texts[index - 1])
            for neighbour in neighbours:
                found = _TIME_RE.search(neighbour)
                if found:
                    hour, minute = int(found.group(1)), int(found.group(2))
                    second = int(found.group(3) or 0)
                    return base.replace(hour=hour, minute=minute, second=second)
            return base
    return None


def _ocr_image(image) -> datetime | None:
    """OCR 一张已解码的图像，返回水印里的时间；没识别到返回 None。"""
    engine = _engine()
    if engine is None:
        raise RuntimeError("OCR 组件不可用（缺少 rapidocr_onnxruntime）")

    import numpy as np
    from PIL import Image

    width, height = image.size
    scale = MAX_SIDE / max(width, height)
    if scale < 1:
        image = image.resize(
            (max(1, int(width * scale)), max(1, int(height * scale))), Image.LANCZOS
        )

    output = engine(np.array(image))
    result = output[0] if isinstance(output, tuple) else output
    if not result:
        return None

    tokens = []
    for row in result:
        box, text = row[0], str(row[1]).strip()
        if text:
            tokens.append((text, box))
    if not tokens:
        return None
    return _to_datetime(_read_order(tokens))


def _video_frames(path: str) -> list:
    """抽取用于识别的视频帧：短视频取开头/中间/结尾，长视频均匀取 5 帧。"""
    import cv2
    from PIL import Image

    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise RuntimeError("无法解码该视频")
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
        duration = total / fps if total > 0 and fps > 0 else 0.0
        if duration > 600:
            positions = [duration * (index + 0.5) / 5 for index in range(5)]
        elif duration > 1:
            positions = [duration * 0.05, duration * 0.5, duration * 0.95]
        else:
            positions = [0.0]

        frames = []
        for position in positions:
            cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, position) * 1000)
            ok, frame = cap.read()
            if not ok:
                continue
            frames.append(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
        if not frames:  # 定位失败时退回从头读几帧
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            for _index in range(3):
                ok, frame = cap.read()
                if not ok:
                    break
                frames.append(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
        return frames
    finally:
        cap.release()


def _read_video(path: str) -> datetime | None:
    """多帧识别后取出现次数最多的时间；票数相同取较晚的。"""
    counts: dict[datetime, int] = {}
    for frame in _video_frames(path):
        value = _ocr_image(frame)
        if value is not None:
            counts[value] = counts.get(value, 0) + 1
    if not counts:
        return None
    return max(counts.items(), key=lambda pair: (pair[1], pair[0]))[0]


def read_watermark(path: str) -> datetime | None:
    """OCR 一张照片或一个视频，返回水印里的时间；没识别到返回 None。"""
    if path.lower().endswith(tuple(VIDEO_EXTS)):
        return _read_video(path)
    return _ocr_image(_load_image(path))


__all__ = ["read_watermark", "available", "MAX_SIDE", "VIDEO_EXTS"]
