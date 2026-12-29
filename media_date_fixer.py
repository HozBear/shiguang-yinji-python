"""时光印记 —— 照片·视频拍摄日期修复（入口）。

把文件名中的日期写入照片 EXIF / 视频拍摄时间。
"""

from __future__ import annotations

import os
import sys
import traceback


def _report(exc: BaseException) -> None:
    detail = "".join(traceback.format_exception(exc))
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("启动失败", detail)
        root.destroy()
    except Exception:
        print(detail, file=sys.stderr)


def main() -> None:
    if getattr(sys, "frozen", False):
        sys.path.insert(0, os.path.dirname(sys.executable))
    try:
        from mdf.gui import main as run

        run()
    except Exception as exc:  # 打包后无控制台，用弹窗提示
        _report(exc)
        raise


if __name__ == "__main__":
    main()
