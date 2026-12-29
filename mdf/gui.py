"""图形界面。"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

from . import core, photos, renamer, videos
from .core import Item

try:  # 窗口拖拽依赖 tkdnd，缺失时自动退化为普通窗口
    from tkinterdnd2 import DND_FILES, TkinterDnD

    _DND_AVAILABLE = True
except Exception:
    DND_FILES = None
    TkinterDnD = None
    _DND_AVAILABLE = False

_BaseTk = TkinterDnD.Tk if _DND_AVAILABLE else tk.Tk

APP_TITLE = "时光印记"
APP_VERSION = "1.1.02"

# ShellExecuteW 返回码说明（<=32 表示失败）
_SHELL_ERRORS = {
    0: "系统资源不足",
    2: "文件不存在",
    3: "路径不存在",
    5: "拒绝访问",
    26: "文件共享冲突",
    27: "文件关联不完整",
    28: "DDE 超时",
    29: "DDE 失败",
    30: "DDE 忙",
    31: "该扩展名没有关联程序",
    32: "找不到可执行程序",
}


def _shell_open(path: str) -> int:
    """用 Windows Shell 打开文件，返回 ShellExecuteW 的状态码（>32 为成功）。"""
    import ctypes

    return int(
        ctypes.windll.shell32.ShellExecuteW(None, "open", os.path.normpath(path), None, None, 1)
    )


STATUS_TAGS = {
    core.ST_WRITTEN: "ok",
    core.ST_OVERWRITTEN: "ok",
    core.ST_FAILED: "err",
    core.ST_HAS_TIME: "warn",
    core.ST_NO_DATE: "muted",
    core.ST_UNSUPPORTED: "muted",
    core.ST_SKIPPED: "muted",
}

ALL_DETAILS = "全部说明"

# 点表头排序时各列取的值（None / 空字符串统一排到最后）
SORT_KEYS = {
    "name": lambda item: item.name.lower(),
    "kind": lambda item: item.kind,
    "parsed": lambda item: item.parsed.value if item.parsed else None,
    "current": lambda item: item.current,
    "wm": lambda item: item.watermark,
    "status": lambda item: item.status,
    "detail": lambda item: item.detail,
}

# 状态筛选：覆盖扫描与写入过程中的每一种结果
STATUS_FILTERS = (
    ("全部状态", None),
    ("可写入", core.ST_PENDING),
    ("已是目标日期", core.ST_SAME),
    ("已有拍摄时间", core.ST_HAS_TIME),
    ("文件名无日期", core.ST_NO_DATE),
    ("不支持的格式", core.ST_UNSUPPORTED),
    ("已写入", core.ST_WRITTEN),
    ("已覆盖", core.ST_OVERWRITTEN),
    ("已跳过", core.ST_SKIPPED),
    ("失败", core.ST_FAILED),
)
WATERMARK_FILTERS = ("全部水印", "有水印时间", "无水印时间")


def resource_path(name: str) -> str:
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def _settings_file() -> str:
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "时光印记", "settings.json")


def load_rename_rule() -> str:
    try:
        with open(_settings_file(), encoding="utf-8") as handle:
            rule = str(json.load(handle).get("rename_rule") or "")
        return rule or renamer.DEFAULT_RULE
    except Exception:
        return renamer.DEFAULT_RULE


def save_rename_rule(rule: str) -> None:
    path = _settings_file()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"rename_rule": rule}, handle, ensure_ascii=False, indent=2)
    except Exception:
        pass


class App(_BaseTk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"{APP_TITLE} v{APP_VERSION}")
        self._taskbar_wndproc = None
        self._taskbar_prev_wndproc = None
        self.after(0, self._apply_taskbar_title)
        self.geometry("1180x660")
        self.minsize(1000, 540)

        self.items: list[Item] = []
        self.row_of: dict[str, str] = {}
        self.item_of: dict[str, Item] = {}
        self.queue: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()
        self.worker: threading.Thread | None = None
        self.rename_rule = load_rename_rule()
        self._rename_plans: list[renamer.Plan] = []
        self._plan_by_path: dict[str, renamer.Plan] = {}

        self.folder_var = tk.StringVar()
        self.recursive_var = tk.BooleanVar(value=True)
        self.overwrite_var = tk.BooleanVar(value=False)
        self.touch_var = tk.BooleanVar(value=False)
        self.filter_type_var = tk.StringVar(value="all")
        self.filter_status_var = tk.StringVar(value="全部状态")
        self.filter_wm_var = tk.StringVar(value="全部水印")
        self.filter_detail_var = tk.StringVar(value="全部说明")
        self.sort_col: str | None = None
        self.sort_desc = False
        self._last_sort: tuple[str, float] | None = None
        self.status_var = tk.StringVar(value="请选择包含照片 / 视频的文件夹")

        self._init_style()
        self._build_ui()
        self._init_dnd()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._set_busy(False)
        self.after(80, self._poll)
        self._apply_startup_folder()

    def _apply_taskbar_title(self) -> None:
        """标题栏保留完整版本号，Windows 任务栏读取不带版本的短标题。"""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes

            self.update_idletasks()
            user32 = ctypes.windll.user32
            wndproc_type = ctypes.WINFUNCTYPE(
                ctypes.c_ssize_t,
                wintypes.HWND,
                wintypes.UINT,
                wintypes.WPARAM,
                wintypes.LPARAM,
            )
            call_window_proc = user32.CallWindowProcW
            call_window_proc.argtypes = [
                ctypes.c_void_p,
                wintypes.HWND,
                wintypes.UINT,
                wintypes.WPARAM,
                wintypes.LPARAM,
            ]
            call_window_proc.restype = ctypes.c_ssize_t
            previous = [None]
            short_title = (APP_TITLE + "\0").encode("utf-16-le")

            @wndproc_type
            def wnd_proc(hwnd, message, wparam, lparam):
                if message == 0x000D:  # WM_GETTEXT
                    if not wparam:
                        return 0
                    count = min(int(wparam) - 1, len(APP_TITLE))
                    if count:
                        ctypes.memmove(lparam, short_title, count * 2)
                    ctypes.c_uint16.from_address(lparam + count * 2).value = 0
                    return count
                if message == 0x000E:  # WM_GETTEXTLENGTH
                    return len(APP_TITLE)
                return call_window_proc(previous[0], hwnd, message, wparam, lparam)

            self._taskbar_wndproc = wnd_proc  # 防止回调被垃圾回收
            set_window_proc = user32.SetWindowLongPtrW
            set_window_proc.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            set_window_proc.restype = ctypes.c_void_p
            previous[0] = set_window_proc(
                self.winfo_id(), -4, ctypes.cast(wnd_proc, ctypes.c_void_p)
            )  # GWL_WNDPROC
            if not previous[0]:
                raise ctypes.WinError()
            self._taskbar_prev_wndproc = previous[0]
            self.title(APP_TITLE)
            self.title(f"{APP_TITLE} v{APP_VERSION}")  # 触发任务栏刷新
        except Exception:
            self.title(f"{APP_TITLE} v{APP_VERSION}")

    def _init_dnd(self) -> None:
        if not _DND_AVAILABLE:
            return
        try:
            self.drop_target_register(DND_FILES)
            self.dnd_bind("<<Drop>>", self._on_drop)
        except Exception:
            pass

    def _on_drop(self, event) -> None:
        if self._busy():
            return
        try:
            paths = list(self.tk.splitlist(event.data))
        except Exception:
            paths = [str(event.data)]
        if not paths:
            return
        target = paths[0]
        if not os.path.isdir(target):
            target = os.path.dirname(target)
        if not os.path.isdir(target):
            return
        self.folder_var.set(os.path.normpath(target))
        self._start_scan()

    def _apply_startup_folder(self) -> None:
        """支持把文件夹拖到 exe 图标上直接打开。"""
        for arg in sys.argv[1:]:
            if os.path.isdir(arg):
                self.folder_var.set(os.path.normpath(arg))
                self.after(200, self._start_scan)
                return

    # ---------- 界面 ----------

    def _init_style(self) -> None:
        family = self._pick_font()
        self._family = family
        style = ttk.Style(self)
        if sys.platform == "win32":
            try:
                style.theme_use("vista")
            except tk.TclError:
                pass
        style.configure(".", font=(family, 10))
        style.configure("Treeview", rowheight=26, font=(family, 10))
        style.configure("Treeview.Heading", font=(family, 10, "bold"))
        style.configure("TButton", padding=(12, 4))
        style.configure("Accent.TButton", font=(family, 10, "bold"))

    def _pick_font(self) -> str:
        available = set(tkfont.families(self))
        for name in (
            "Microsoft YaHei UI",
            "Microsoft YaHei",
            "PingFang SC",
            "Noto Sans CJK SC",
            "WenQuanYi Micro Hei",
            "Segoe UI",
        ):
            if name in available:
                return name
        return tkfont.nametofont("TkDefaultFont").actual("family")

    def _build_ui(self) -> None:
        pad = {"padx": 10, "pady": 6}

        top = ttk.Frame(self)
        top.pack(fill="x", **pad)

        ttk.Label(top, text="文件夹：").pack(side="left")
        entry = ttk.Entry(top, textvariable=self.folder_var)
        entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ttk.Button(top, text="浏览…", command=self._choose_folder).pack(side="left")

        options = ttk.Frame(self)
        options.pack(fill="x", padx=10)
        ttk.Checkbutton(options, text="包含子文件夹", variable=self.recursive_var).pack(side="left")
        ttk.Checkbutton(options, text="覆盖已有拍摄日期", variable=self.overwrite_var).pack(side="left", padx=(16, 0))
        ttk.Checkbutton(options, text="同时修改文件时间", variable=self.touch_var).pack(side="left", padx=(16, 0))

        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=10, pady=8)
        self.btn_scan = ttk.Button(bar, text="开始扫描", command=self._start_scan)
        self.btn_scan.pack(side="left")
        self.btn_ocr = ttk.Button(bar, text="识别水印时间", command=self._start_ocr)
        self.btn_ocr.pack(side="left", padx=(6, 0))
        self.btn_apply_file = ttk.Button(
            bar, text="文件名→拍摄时间", style="Accent.TButton",
            command=lambda: self._start_apply("file"),
        )
        self.btn_apply_file.pack(side="left", padx=(12, 0))
        self.btn_apply_wm = ttk.Button(
            bar, text="水印时间→拍摄时间", style="Accent.TButton",
            command=lambda: self._start_apply("watermark"),
        )
        self.btn_apply_wm.pack(side="left", padx=(6, 0))
        self.btn_rename = tk.Button(
            bar, text="拍摄时间→文件名", command=self._on_rename_click,
            font=(self._family, 10), padx=10, pady=2, bd=1, relief="groove",
            highlightthickness=0, bg="#f0f0f0", fg="#1a1a1a", activebackground="#e4e4e4",
        )
        self.btn_rename.pack(side="left", padx=(12, 0))
        self.btn_rename_cfg = ttk.Button(
            bar, text="⚙", width=2, command=self._open_rename_settings,
        )
        self.btn_rename_cfg.pack(side="left", padx=(2, 0))
        self.btn_stop = ttk.Button(bar, text="停止", command=self._stop, state="disabled")
        self.btn_stop.pack(side="left", padx=(12, 0))
        self.btn_check = ttk.Button(bar, text="环境自检", command=self._start_check)
        self.btn_check.pack(side="left", padx=(6, 0))

        self.progress = ttk.Progressbar(bar, mode="determinate", length=260)
        self.progress.pack(side="right", padx=(6, 0))
        self.progress_label = ttk.Label(bar, text="", width=12, anchor="e")
        self.progress_label.pack(side="right")

        filters = ttk.Frame(self)
        filters.pack(fill="x", padx=10, pady=(0, 6))
        ttk.Label(filters, text="类型：").pack(side="left")
        for text, value in (("全部", "all"), ("照片", "photo"), ("视频", "video")):
            ttk.Radiobutton(
                filters, text=text, value=value, variable=self.filter_type_var,
                style="Toolbutton", command=self._on_filter,
            ).pack(side="left", padx=(0, 4))

        ttk.Label(filters, text="  状态：").pack(side="left")
        self.status_box = ttk.Combobox(
            filters, textvariable=self.filter_status_var, state="readonly", width=13,
            values=[name for name, _value in STATUS_FILTERS],
        )
        self.status_box.pack(side="left")
        self.status_box.bind("<<ComboboxSelected>>", lambda _e: self._on_filter())

        ttk.Label(filters, text="  水印：").pack(side="left")
        self.wm_box = ttk.Combobox(
            filters, textvariable=self.filter_wm_var, state="readonly", width=11,
            values=list(WATERMARK_FILTERS),
        )
        self.wm_box.pack(side="left")
        self.wm_box.bind("<<ComboboxSelected>>", lambda _e: self._on_filter())

        ttk.Label(filters, text="  说明：").pack(side="left")
        self.detail_box = ttk.Combobox(
            filters, textvariable=self.filter_detail_var, state="readonly", width=34,
        )
        self.detail_box.pack(side="left")
        self.detail_box.bind("<<ComboboxSelected>>", lambda _e: self._on_filter())
        self.detail_box.configure(values=[ALL_DETAILS])

        table = ttk.Frame(self)
        table.pack(fill="both", expand=True, padx=10)
        columns = ("name", "kind", "parsed", "current", "wm", "status", "detail")
        headings = {
            "name": ("文件", 240),
            "kind": ("类型", 50),
            "parsed": ("文件名日期", 145),
            "current": ("当前拍摄时间", 145),
            "wm": ("水印时间", 145),
            "status": ("状态", 95),
            "detail": ("说明", 180),
        }
        self.tree = ttk.Treeview(
            table, columns=columns, show="headings", selectmode="extended",
        )
        for key in columns:
            text, width = headings[key]
            self.tree.heading(key, text=text, command=lambda col=key: self._on_sort_click(col))
            self.tree.column(key, width=width, anchor="w", stretch=key in ("name", "detail"))
        self._head_texts = {key: text for key, (text, _width) in headings.items()}
        self.tree.tag_configure("ok", foreground="#137333")
        self.tree.tag_configure("err", foreground="#c5221f")
        self.tree.tag_configure("warn", foreground="#a05a00")
        self.tree.tag_configure("muted", foreground="#80868b")
        self.tree.tag_configure("preview", foreground="#c5221f")

        yscroll = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=yscroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        yscroll.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", self._on_double_click)
        self.tree.bind("<Button-3>", self._on_right_click)
        self.tree.bind("<Control-a>", self._select_all)
        self.tree.bind("<Control-A>", self._select_all)

        bottom = ttk.Frame(self)
        bottom.pack(fill="x", padx=10, pady=(6, 2))
        ttk.Label(bottom, textvariable=self.status_var, anchor="w").pack(side="left", fill="x", expand=True)

        hint = ttk.Label(
            self,
            text=(
                "提示：支持 JPEG/WebP/PNG/HEIC 照片与 MP4/MOV 视频，可将文件夹直接拖入窗口；"
                "双击条目用默认程序打开，右键可单独写入、忽略或打开所在文件夹。\n"
                "照片或视频上带时间水印（微信、水印相机等）时，先点「识别水印时间」（视频按帧抽样识别），结果确认后再写入。\n"
                "点「拍摄时间→文件名」可先预览新文件名（文件名变红），再点一次「确认改名」执行；右侧小齿轮设置命名规则。\n"
                "PNG 写入 eXIf 块、HEIC 由 ExifTool 写入，资源管理器可能不显示；视频时间按 UTC 存储、按本地时区显示。"
            ),
            foreground="#80868b",
            anchor="w",
            justify="left",
            wraplength=1120,
        )
        hint.pack(fill="x", padx=10, pady=(0, 8))

    # ---------- 交互 ----------

    def _choose_folder(self) -> None:
        folder = filedialog.askdirectory(title="选择照片 / 视频所在文件夹")
        if folder:
            self.folder_var.set(os.path.normpath(folder))

    def _start_scan(self) -> None:
        folder = self.folder_var.get().strip().strip('"')
        if not folder or not os.path.isdir(folder):
            messagebox.showwarning("提示", "请先选择一个有效的文件夹。")
            return
        self.items = []
        self.row_of.clear()
        self.tree.delete(*self.tree.get_children())
        self.progress.configure(value=0, maximum=1)
        self.progress_label.configure(text="")
        self.status_var.set("正在扫描…")
        self._set_busy(True)

        recursive = self.recursive_var.get()
        self.stop_event = threading.Event()
        stop = self.stop_event

        def work() -> None:
            def progress(done: int, total: int, name: str) -> None:
                self.queue.put(("progress", done, total, name))

            try:
                items = core.scan(folder, recursive, stop, progress)
            except Exception as exc:
                self.queue.put(("error", f"扫描失败：{exc}"))
                return
            self.queue.put(("scanned", items, stop.is_set()))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def _start_apply(self, source: str = "auto", targets: list[Item] | None = None, force: bool = False) -> None:
        if targets is None:
            targets = [
                i for i in self.items
                if self._visible(i) and i.ext in core.SUPPORTED_EXTS and i.target_for(source) is not None
            ]
        else:
            targets = [i for i in targets if i.ext in core.SUPPORTED_EXTS and i.target_for(source) is not None]
        if not targets:
            messagebox.showinfo("提示", "当前筛选下没有可写入的文件，请先扫描或识别水印。")
            return

        overwrite = True if force else self.overwrite_var.get()
        pending = [i for i in targets if i.status not in (core.ST_WRITTEN, core.ST_OVERWRITTEN)]
        need = [
            i for i in pending
            if i.current != i.target_for(source) and (overwrite or i.current is None)
        ]
        if not need:
            if any(i.current is not None for i in pending):
                messagebox.showinfo(
                    "提示",
                    "文件名中的日期与已有拍摄时间一致，或文件本身已带拍摄时间。\n"
                    "如需改写已有拍摄时间，请勾选「覆盖已有拍摄日期」。",
                )
            else:
                messagebox.showinfo("提示", "没有需要写入的文件。")
            return

        existing = sum(1 for i in need if i.current is not None)
        label = {"file": "文件名中的日期", "watermark": "水印时间"}.get(source, "解析出的日期")
        text = f"将把{label}写入 {len(need)} 个文件的拍摄时间。"
        if existing:
            text += f"\n其中 {existing} 个已有拍摄时间，将被覆盖。"
        if not messagebox.askokcancel("确认写入", f"{text}\n\n建议先备份原始文件，是否继续？"):
            return

        count = len(need)
        self.progress.configure(value=0, maximum=max(1, count))
        self.progress_label.configure(text="")
        self.status_var.set("正在写入…")
        self._set_busy(True)

        touch = self.touch_var.get()
        self.stop_event = threading.Event()
        stop = self.stop_event

        def work() -> None:
            def progress(done: int, total: int, name: str) -> None:
                self.queue.put(("progress", done, total, name))

            try:
                core.apply_items(
                    targets,
                    overwrite=overwrite,
                    touch_file_time=touch,
                    stop=stop,
                    progress=progress,
                    on_item=lambda item: self.queue.put(("item", item)),
                    source=source,
                )
            except Exception as exc:
                self.queue.put(("error", f"写入失败：{exc}"))
                return
            self.queue.put(("applied", stop.is_set()))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    # ---------- 按拍摄时间改名 ----------

    def _on_rename_click(self) -> None:
        """第一次点击预览新文件名，第二次点击真正改名。"""
        if self._rename_plans:
            self._confirm_rename()
            return
        self._start_rename_preview([
            i for i in self.items
            if self._visible(i) and i.ext in core.SUPPORTED_EXTS and not i.ignored
        ])

    def _start_rename_preview(self, targets: list[Item]) -> None:
        """进入改名预览：只改表格显示名，不动磁盘。"""
        targets = [i for i in targets if i.ext in core.SUPPORTED_EXTS and not i.ignored]
        if not targets:
            messagebox.showinfo("提示", "当前没有可改名的文件，请先扫描。")
            return
        plans = renamer.plan_renames(targets, self.rename_rule)
        usable = [p for p in plans if p.new_name and not p.note]
        if not usable:
            messagebox.showinfo(
                "提示",
                "按当前命名规则没有可改名的文件。\n"
                "无拍摄时间、名称已相同或规则为空都会跳过。",
            )
            return
        if self._rename_plans:
            self._cancel_rename_preview()
        self._rename_plans = plans
        self._plan_by_path = {p.item.path: p for p in usable}
        self.btn_rename.configure(
            text="确认改名", bg="#d93025", fg="white", activebackground="#b3261e",
        )
        self._fill_rows()
        self.status_var.set(
            f"预览：{len(usable)} 个文件将改名，跳过 {len(plans) - len(usable)} 个；"
            "再点一次「确认改名」执行。"
        )

    def _cancel_rename_preview(self) -> None:
        if not self._rename_plans:
            return
        self._rename_plans = []
        self._plan_by_path = {}
        self.btn_rename.configure(
            text="拍摄时间→文件名", bg="#f0f0f0", fg="#1a1a1a", activebackground="#e4e4e4",
        )
        self._fill_rows()

    def _confirm_rename(self) -> None:
        plans = self._rename_plans
        usable = [p for p in plans if p.new_name and not p.note]
        conflicts = renamer.find_conflicts(plans)
        if conflicts:
            self._cancel_rename_preview()
            suffix = f"\n…共 {len(conflicts)} 个" if len(conflicts) > 10 else ""
            messagebox.showerror(
                "无法改名",
                "这些目标名已被占用：\n" + "\n".join(conflicts[:10]) + suffix
                + "\n\n未改动任何文件，请调整命名规则后重试。",
            )
            return

        self._cancel_rename_preview()
        total = len(usable)
        self.progress.configure(value=0, maximum=max(1, total))
        self.progress_label.configure(text=f"0/{total}")
        self.status_var.set(f"正在改名：0/{total}")
        self._set_busy(True)
        self.stop_event = threading.Event()
        stop = self.stop_event

        def work() -> None:
            def progress(done: int, count: int, name: str) -> None:
                self.queue.put(("progress", done, count, name))

            try:
                renamed, failed = renamer.apply_plans(plans, stop=stop, progress=progress)
            except Exception as exc:
                self.queue.put(("error", f"改名失败：{exc}"))
                return
            self.queue.put(("renamed", plans, renamed, failed, stop.is_set()))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def _open_rename_settings(self) -> None:
        if self._busy():
            return
        win = tk.Toplevel(self)
        win.title("命名规则")
        win.transient(self)
        win.resizable(False, False)
        body = ttk.Frame(win, padding=14)
        body.pack(fill="both", expand=True)

        ttk.Label(body, text="文件名规则（扩展名自动保留，不用写）").pack(anchor="w")
        rule_var = tk.StringVar(value=self.rename_rule)
        entry = ttk.Entry(body, textvariable=rule_var, width=54)
        entry.pack(fill="x", pady=(4, 10))
        entry.icursor("end")
        entry.focus_set()

        chips = ttk.Frame(body)
        chips.pack(fill="x")
        for index, (var, label) in enumerate(renamer.VARIABLES):
            def insert(value: str = var) -> None:
                entry.insert(tk.INSERT, value)
                entry.focus_set()

            ttk.Button(chips, text=f"{var}  {label}", width=15, command=insert).grid(
                row=index // 4, column=index % 4, padx=(0, 4), pady=2, sticky="w",
            )

        sample = ttk.Label(body, text="", foreground="#137333")
        sample.pack(anchor="w", pady=(10, 0))

        def refresh(*_args) -> None:
            shot = next((i.current for i in self.items if i.current is not None), None)
            stem = renamer.build_stem(rule_var.get(), shot or datetime(2024, 3, 4, 8, 33, 38))
            sample.configure(text=f"示例：{stem or '（空）'}.jpg")

        rule_var.trace_add("write", refresh)
        refresh()

        ttk.Label(
            body,
            text=(
                "变量：{YYYY} 年、{MM} 月、{DD} 日、{hh} 时、{mm} 分、{ss} 秒、"
                "{Date} 完整时间、{Current} 原名。\n"
                '可自行插入 - _ . 空格 等字符；\\ / : * ? " < > | 会被删除，'
                "重名时自动加 _01 编号。"
            ),
            foreground="#80868b",
            justify="left",
        ).pack(anchor="w", pady=(8, 0))

        def close() -> None:
            win.destroy()
            if self._rename_plans:
                self._cancel_rename_preview()

        def reset() -> None:
            rule_var.set(renamer.DEFAULT_RULE)

        def save() -> None:
            rule = rule_var.get().strip()
            if not rule:
                messagebox.showwarning("命名规则", "规则不能为空。", parent=win)
                return
            self.rename_rule = rule
            save_rename_rule(rule)
            close()
            self.status_var.set(f"命名规则已保存：{rule}")

        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=(12, 0))
        ttk.Button(buttons, text="恢复默认", command=reset).pack(side="left")
        ttk.Button(buttons, text="保存", command=save).pack(side="right")
        ttk.Button(buttons, text="取消", command=close).pack(side="right", padx=(0, 6))
        win.protocol("WM_DELETE_WINDOW", close)
        win.grab_set()

    def _start_ocr(self) -> None:
        photos = [
            i for i in self.items
            if self._visible(i)
            and i.kind in (core.KIND_PHOTO, core.KIND_VIDEO)
            and i.status not in (core.ST_UNSUPPORTED, core.ST_WRITTEN, core.ST_OVERWRITTEN)
        ]
        if not photos:
            messagebox.showinfo("提示", "当前筛选下没有可识别的照片或视频。\n可先用状态筛选缩小范围。")
            return
        if not messagebox.askokcancel(
            "识别水印时间",
            f"将对 {len(photos)} 个照片 / 视频做文字识别（照片约 1~2 秒，视频按抽帧约 1~3 秒，可随时停止）。\n"
            "识别结果只会显示在「水印时间」列，确认后点「水印时间→拍摄时间」才会修改文件。",
        ):
            return

        self._run_ocr(photos)

    def _run_ocr(self, photos: list[Item]) -> None:
        """后台识别一组照片 / 视频的水印，带进度条与「停止」。"""
        photos = [
            i for i in photos
            if i.kind in (core.KIND_PHOTO, core.KIND_VIDEO)
            and i.status not in (core.ST_UNSUPPORTED, core.ST_WRITTEN, core.ST_OVERWRITTEN)
        ]
        if not photos:
            messagebox.showinfo("提示", "所选条目里没有可识别的照片或视频。")
            return
        for item in photos:
            item.ignored = False
        total = len(photos)
        self.progress.configure(value=0, maximum=max(1, total))
        self.progress_label.configure(text=f"0/{total}")
        self.status_var.set(f"正在识别水印：0/{total}")
        self._set_busy(True)
        self.stop_event = threading.Event()
        stop = self.stop_event

        def work() -> None:
            def progress(done: int, count: int, name: str) -> None:
                self.queue.put(("progress", done, count, name))

            try:
                found, handled = core.ocr_items(
                    photos, stop=stop, progress=progress,
                    on_item=lambda item: self.queue.put(("wm", item)),
                )
            except Exception as exc:
                self.queue.put(("error", f"识别失败：{exc}"))
                return
            self.queue.put(("ocr_done", found, handled, stop.is_set()))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def _start_check(self) -> None:
        self.status_var.set("正在自检…")
        self._set_busy(True)
        self.stop_event = threading.Event()

        def work() -> None:
            from . import selfcheck

            try:
                results = selfcheck.run_checks()
            except Exception as exc:
                self.queue.put(("error", f"自检失败：{exc}"))
                return
            self.queue.put(("check", results))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def _stop(self) -> None:
        self.stop_event.set()
        self.status_var.set("正在停止…")

    def _on_close(self) -> None:
        if self._busy():
            if not messagebox.askokcancel("退出", "任务正在运行，确定要退出吗？"):
                return
            self.stop_event.set()
        self.destroy()

    def _busy(self) -> bool:
        return str(self.btn_scan["state"]) == "disabled"

    def _set_busy(self, busy: bool) -> None:
        self.btn_scan.configure(state="disabled" if busy else "normal")
        state = "disabled" if busy or not self.items else "normal"
        self.btn_apply_file.configure(state=state)
        self.btn_apply_wm.configure(state=state)
        self.btn_ocr.configure(state=state)
        self.btn_rename.configure(state=state)
        self.btn_rename_cfg.configure(state="disabled" if busy else "normal")
        self.btn_check.configure(state="disabled" if busy else "normal")
        self.btn_stop.configure(state="normal" if busy else "disabled")
        if busy:
            self._cancel_rename_preview()

    # ---------- 条目操作 ----------

    def _item_at(self, event) -> Item | None:
        iid = self.tree.identify_row(event.y)
        if not iid:
            return None
        return self.item_of.get(iid)

    def _open_path(self, path: str) -> None:
        """双击 / 右键打开：放到后台线程，主线程在处理扫描、识别时也能立刻打开。"""
        name = os.path.basename(path)
        if not os.path.exists(path):
            messagebox.showwarning("打开失败", f"文件已不存在：\n{path}")
            return
        self.status_var.set(f"正在打开：{name}")
        threading.Thread(target=self._do_open, args=(path,), daemon=True).start()

    def _do_open(self, path: str) -> None:
        name = os.path.basename(path)
        try:
            if sys.platform == "win32":
                code = _shell_open(path)
                if code <= 32:
                    raise OSError(_SHELL_ERRORS.get(code, f"系统调用失败（{code}）"))
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as exc:
            try:
                subprocess.Popen(
                    ["explorer", os.path.normpath(path)] if sys.platform == "win32" else ["xdg-open", path]
                )
                self.queue.put(("status", f"已交给系统打开：{name}"))
                return
            except Exception:
                pass
            self.queue.put((
                "open_error", path,
                f"无法打开：\n{path}\n\n{exc}\n\n"
                "可能是该扩展名没有默认程序。可在资源管理器里右键 → 打开方式，"
                "先指定一个程序后重试。",
            ))
            return
        self.queue.put(("status", f"已打开：{name}"))

    def _reveal_path(self, path: str) -> None:
        try:
            if sys.platform == "win32":
                subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", path])
            else:
                subprocess.Popen(
                    ["xdg-open", os.path.dirname(path)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
        except Exception as exc:
            messagebox.showerror("打开失败", f"无法打开所在文件夹：\n{exc}")

    def _copy_text(self, text: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)
        self.status_var.set("已复制到剪贴板")

    def _write_items(self, items: list[Item], source: str = "auto") -> None:
        writable = [i for i in items if i.target_for(source) is not None]
        if not writable:
            messagebox.showinfo("提示", "所选文件没有可写入的日期。")
            return
        if len(writable) == 1:
            item = writable[0]
            target = item.target_for(source)
            if item.current is not None and item.current != target:
                if not messagebox.askokcancel(
                    "确认写入",
                    f"{item.name}\n\n已有拍摄时间：{item.current_text}\n"
                    f"将覆盖为：{target:%Y-%m-%d %H:%M:%S}\n\n是否继续？",
                ):
                    return
            for entry in writable:
                entry.ignored = False
            core.apply_items(writable, overwrite=True, touch_file_time=self.touch_var.get(), source=source)
            self._update_row(item)
            self._refresh_detail_options()
            self.status_var.set(f"{item.name}：{item.status}")
            return
        self._start_apply(source, targets=writable, force=True)

    def _reload_items(self, items: list[Item]) -> None:
        for item in items:
            try:
                item.current = (
                    photos.read_shot_time(item.path)
                    if item.ext in core.PHOTO_EXTS
                    else videos.read_shot_time(item.path)
                )
                item.detail = ""
                core.recheck(item)
            except Exception as exc:
                item.current = None
                item.detail = f"读取失败：{exc}"
            self._update_row(item)

    def _ocr_items(self, items: list[Item]) -> None:
        self._run_ocr([i for i in items if i.kind in (core.KIND_PHOTO, core.KIND_VIDEO)])

    def _toggle_ignores(self, items: list[Item], ignored: bool) -> None:
        for item in items:
            item.ignored = ignored
            if ignored:
                item.status = core.ST_SKIPPED
                item.detail = "已手动忽略（本条不写入）"
            else:
                core.recheck(item)
            self._update_row(item)
        self._refresh_detail_options()
        self.status_var.set(f"已忽略 {len(items)} 个" if ignored else f"已取消忽略 {len(items)} 个")

    def _selected_items(self) -> list[Item]:
        return [self.item_of[iid] for iid in self.tree.selection() if iid in self.item_of]

    def _on_double_click(self, event) -> None:
        item = self._item_at(event)
        if item is not None:
            self._open_path(item.path)

    def _select_all(self, _event=None) -> str:
        self.tree.selection_set(self.tree.get_children())
        return "break"

    def _on_right_click(self, event) -> None:
        item = self._item_at(event)
        if item is None:
            return
        iid = self.row_of.get(item.path)
        chosen = self._selected_items()
        if iid is None or item not in chosen:
            # 右键点在选择之外：切换成只选这一条
            self.tree.selection_set(iid)
            chosen = [item]
        count = len(chosen)
        suffix = f"（{count} 个）" if count > 1 else ""
        menu = tk.Menu(self, tearoff=False)
        menu.add_command(
            label=f"打开文件（默认程序）{suffix}",
            command=lambda: [self._open_path(entry.path) for entry in chosen],
        )
        menu.add_command(
            label="打开所在文件夹",
            command=lambda: self._reveal_path(chosen[0].path),
        )
        menu.add_separator()
        menu.add_command(
            label=f"文件名→拍摄时间{suffix}",
            state="normal" if any(i.target_for("file") for i in chosen) else "disabled",
            command=lambda: self._write_items(chosen, "file"),
        )
        menu.add_command(
            label=f"水印时间→拍摄时间{suffix}",
            state="normal" if any(i.target_for("watermark") for i in chosen) else "disabled",
            command=lambda: self._write_items(chosen, "watermark"),
        )
        menu.add_command(
            label=f"重新读取拍摄时间{suffix}",
            command=lambda: self._reload_items(chosen),
        )
        previewing = bool(self._rename_plans) and {
            plan.item.path for plan in self._rename_plans
        } == {i.path for i in chosen}
        if previewing:
            menu.add_command(
                label=f"确认改名{suffix}",
                command=self._confirm_rename,
            )
        else:
            menu.add_command(
                label=f"拍摄时间→文件名{suffix}",
                state="normal" if any(i.current is not None for i in chosen) else "disabled",
                command=lambda: self._start_rename_preview(chosen),
            )
        if any(i.kind in (core.KIND_PHOTO, core.KIND_VIDEO) for i in chosen):
            menu.add_command(
                label=f"识别水印时间{suffix}",
                state="normal" if any(
                    i.kind in (core.KIND_PHOTO, core.KIND_VIDEO)
                    and i.status not in (core.ST_WRITTEN, core.ST_OVERWRITTEN)
                    for i in chosen
                ) else "disabled",
                command=lambda: self._ocr_items(chosen),
            )
        menu.add_separator()
        menu.add_command(
            label="复制文件名" if count == 1 else f"复制文件名（{count} 个）",
            command=lambda: self._copy_text("\n".join(i.name for i in chosen)),
        )
        menu.add_command(
            label="复制文件路径" if count == 1 else f"复制路径（{count} 个）",
            command=lambda: self._copy_text("\n".join(i.path for i in chosen)),
        )
        date_text = "\n".join(
            text for text in (i.parsed_text or i.watermark_text for i in chosen) if text
        )
        menu.add_command(
            label="复制解析出的日期",
            state="normal" if date_text else "disabled",
            command=lambda: self._copy_text(date_text),
        )
        menu.add_separator()
        all_ignored = all(i.ignored for i in chosen)
        if all_ignored:
            menu.add_command(
                label=f"取消忽略{suffix}",
                command=lambda: self._toggle_ignores(chosen, False),
            )
        else:
            menu.add_command(
                label=f"本条忽略（不写入）{suffix}",
                command=lambda: self._toggle_ignores(chosen, True),
            )
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    # ---------- 队列 ----------

    def _poll(self) -> None:
        try:
            while True:
                message = self.queue.get_nowait()
                self._handle(message)
        except queue.Empty:
            pass
        self.after(80, self._poll)

    def _handle(self, message: tuple) -> None:
        kind = message[0]
        if kind == "progress":
            _, done, total, name = message
            self.progress.configure(maximum=max(1, total), value=done)
            self.progress_label.configure(text=f"{done}/{total}")
            self.status_var.set(f"正在处理：{name}")
        elif kind == "scanned":
            _, items, stopped = message
            self.items = items
            self._refresh_detail_options()
            self._fill_rows()
            self._set_busy(False)
            counts = core.summarize(items)
            prefix = "已停止，" if stopped else ""
            self.status_var.set(
                f"{prefix}共找到 {counts['total']} 个文件：待写入 {counts['write']}，"
                f"已是目标日期 {counts['same']}，已有拍摄时间 {counts['has']}，"
                f"其他跳过 {counts['skip']}，失败 {counts['fail']}"
            )
        elif kind == "applied":
            _, stopped = message
            self._refresh_detail_options()
            self._fill_rows()
            self._set_busy(False)
            counts = core.summarize(self.items)
            prefix = "已停止，" if stopped else "完成："
            self.status_var.set(
                f"{prefix}已写入 {counts['done']} 个，保留原时间 {counts['has']} 个，"
                f"失败 {counts['fail']} 个，未处理 {counts['write']} 个"
            )
        elif kind == "renamed":
            _, plans, renamed, failed, stopped = message
            self._refresh_detail_options()
            self._fill_rows()
            self._set_busy(False)
            skipped = [p for p in plans if p.note]
            reasons: dict[str, int] = {}
            for plan in skipped:
                reasons[plan.note] = reasons.get(plan.note, 0) + 1
            prefix = "已停止，" if stopped else ""
            text = f"{prefix}改名完成：成功 {renamed} 个"
            if failed:
                text += f"，失败 {failed} 个"
            if skipped:
                text += "，跳过 " + "，".join(f"{k} {v} 个" for k, v in reasons.items())
            self.status_var.set(text)
            failures = [f"{p.item.name}：{p.note}" for p in plans if p.note.startswith("改名失败")]
            if failures:
                messagebox.showwarning("改名结果", "\n".join(failures[:10]))
        elif kind == "item":
            self._update_row(message[1])
        elif kind == "wm":
            self._update_row(message[1])
        elif kind == "ocr_done":
            _, found, total, stopped = message
            self._refresh_detail_options()
            self._fill_rows()
            self._set_busy(False)
            prefix = "已停止，" if stopped else ""
            self.status_var.set(
                f"{prefix}水印识别完成：处理 {total} 个，识别到时间 {found} 个，"
                "确认后点「水印时间→拍摄时间」"
            )
        elif kind == "check":
            _, results = message
            self._set_busy(False)
            lines = [
                f"{'正常' if ok else '异常'}    {name}：{note}"
                for name, ok, note in results
            ]
            bad = sum(1 for _name, ok, _note in results if not ok)
            self.status_var.set("自检完成" if not bad else f"自检完成：{bad} 项异常")
            messagebox.showinfo("环境自检", "\n".join(lines))
        elif kind == "status":
            self.status_var.set(message[1])
        elif kind == "open_error":
            _, path, text = message
            self.status_var.set(f"打开失败：{os.path.basename(path)}")
            messagebox.showerror("打开失败", text)
        elif kind == "error":
            self._set_busy(False)
            self.status_var.set(message[1])
            messagebox.showerror("出错了", message[1])

    # ---------- 表格 ----------

    def _plan_for(self, item: Item) -> renamer.Plan | None:
        return self._plan_by_path.get(item.path)

    def _row_values(self, item: Item) -> tuple:
        plan = self._plan_for(item)
        return (
            plan.new_name if plan is not None else item.name,
            item.kind, item.parsed_text, item.current_text,
            item.watermark_text, item.status, item.detail,
        )

    def _row_tag(self, item: Item) -> str:
        if self._plan_for(item) is not None:
            return "preview"
        return STATUS_TAGS.get(item.status, "")

    def _visible(self, item: Item) -> bool:
        kind = self.filter_type_var.get()
        if kind == "photo" and item.kind != core.KIND_PHOTO:
            return False
        if kind == "video" and item.kind != core.KIND_VIDEO:
            return False

        status_name = self.filter_status_var.get()
        if status_name and status_name != "全部状态":
            wanted = dict(STATUS_FILTERS).get(status_name)
            if wanted is not None and item.status != wanted:
                return False

        wm_mode = self.filter_wm_var.get()
        if wm_mode == "有水印时间" and item.watermark is None:
            return False
        if wm_mode == "无水印时间" and item.watermark is not None:
            return False

        detail = self.filter_detail_var.get()
        if detail and detail != ALL_DETAILS and item.detail != detail:
            return False
        return True

    def _refresh_detail_options(self) -> None:
        values = sorted({item.detail for item in self.items if item.detail})
        current = self.filter_detail_var.get()
        self.detail_box.configure(values=[ALL_DETAILS, *values])
        if current and current != ALL_DETAILS and current not in values:
            self.filter_detail_var.set(ALL_DETAILS)

    def _on_filter(self) -> None:
        self._cancel_rename_preview()
        self._fill_rows()
        if self.items:
            self.status_var.set(f"筛选：显示 {len(self.row_of)} / {len(self.items)} 个文件")

    def _on_sort_click(self, col: str) -> None:
        """单击表头排序，0.6 秒内再点同一列（即双击）恢复默认顺序。"""
        self._cancel_rename_preview()
        now = time.monotonic()
        if self._last_sort and self._last_sort[0] == col and now - self._last_sort[1] <= 0.6:
            self.sort_col = None
            self.sort_desc = False
            self._last_sort = None
            self._refresh_headings()
            self._fill_rows()
            self.status_var.set("已恢复默认顺序")
            return
        if self.sort_col == col:
            self.sort_desc = not self.sort_desc
        else:
            self.sort_col = col
            self.sort_desc = False
        self._last_sort = (col, now)
        self._refresh_headings()
        self._fill_rows()
        name = self._head_texts.get(col, col)
        self.status_var.set(f"按「{name}」{'降序' if self.sort_desc else '升序'}排序")

    def _refresh_headings(self) -> None:
        for key, text in self._head_texts.items():
            mark = ""
            if self.sort_col == key:
                mark = " ▼" if self.sort_desc else " ▲"
            self.tree.heading(key, text=text + mark)

    def _ordered(self, items: list[Item]) -> list[Item]:
        fn = SORT_KEYS.get(self.sort_col or "")
        if fn is None:
            return items
        valued: list[Item] = []
        empty: list[Item] = []
        for item in items:
            value = fn(item)
            (empty if value is None or value == "" else valued).append(item)
        valued.sort(key=fn, reverse=self.sort_desc)
        return valued + empty

    def _fill_rows(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self.row_of.clear()
        self.item_of.clear()
        visible = [item for item in self.items if self._visible(item)]
        for item in self._ordered(visible):
            iid = self.tree.insert(
                "",
                "end",
                values=self._row_values(item),
                tags=(self._row_tag(item),),
            )
            self.row_of[item.path] = iid
            self.item_of[iid] = item

    def _update_row(self, item: Item) -> None:
        iid = self.row_of.get(item.path)
        if iid is None:
            return
        self.tree.item(iid, values=self._row_values(item), tags=(self._row_tag(item),))


def main() -> None:
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    app = App()
    icon = resource_path("icon.ico")
    if os.path.exists(icon):
        try:
            app.iconbitmap(icon)
        except tk.TclError:
            pass
    app.mainloop()


__all__ = ["main", "App"]
