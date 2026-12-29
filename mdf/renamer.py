"""按拍摄时间重命名文件。"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from .core import Item

DEFAULT_RULE = "{YYYY}{MM}{DD}_{hh}{mm}{ss}"

# 界面里可一键插入的变量
VARIABLES = (
    ("{YYYY}", "年"),
    ("{MM}", "月"),
    ("{DD}", "日"),
    ("{hh}", "时"),
    ("{mm}", "分"),
    ("{ss}", "秒"),
    ("{Date}", "完整时间"),
    ("{Current}", "原名"),
)

# Windows 文件名不允许的字符，按 rename-photos 的做法直接删除
_INVALID = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def _values(shot: datetime, original: str) -> dict[str, str]:
    return {
        "{YYYY}": f"{shot.year:04d}",
        "{MM}": f"{shot.month:02d}",
        "{DD}": f"{shot.day:02d}",
        "{hh}": f"{shot.hour:02d}",
        "{mm}": f"{shot.minute:02d}",
        "{ss}": f"{shot.second:02d}",
        "{Date}": shot.strftime("%Y-%m-%d %H.%M.%S"),
        "{Current}": original,
        "{current}": original,
    }


def build_stem(rule: str, shot: datetime, original: str = "") -> str:
    """按规则生成不含扩展名的主名；非法字符删除，首尾空白与点去掉。"""
    text = rule or ""
    for key, value in _values(shot, original).items():
        if key in text:
            text = text.replace(key, value)
    return _INVALID.sub("", text).strip().rstrip(". ")


@dataclass
class Plan:
    item: Item
    new_name: str = ""
    note: str = ""

    @property
    def target_path(self) -> str:
        return os.path.join(os.path.dirname(self.item.path), self.new_name)


def plan_renames(items: Iterable[Item], rule: str) -> list[Plan]:
    """为每条目算出新文件名；不能改名的在 note 里写明原因。"""
    plans: list[Plan] = []
    for item in items:
        plan = Plan(item)
        if item.current is None:
            plan.note = "无拍摄时间"
        else:
            ext = os.path.splitext(item.name)[1]
            stem = build_stem(rule, item.current, os.path.splitext(item.name)[0])
            if not stem:
                plan.note = "规则生成的名称为空"
            else:
                plan.new_name = stem + ext
                if plan.new_name == item.name:
                    plan.note = "名称已相同"
        plans.append(plan)

    counts: dict[str, int] = {}
    for plan in plans:
        if plan.new_name and not plan.note:
            key = plan.new_name.lower()
            counts[key] = counts.get(key, 0) + 1

    used: dict[str, int] = {}
    for plan in plans:
        if plan.note or not plan.new_name:
            continue
        key = plan.new_name.lower()
        total = counts.get(key, 1)
        if total <= 1:
            continue
        used[key] = used.get(key, 0) + 1
        width = len(str(total))
        stem, ext = os.path.splitext(plan.new_name)
        plan.new_name = f"{stem}_{used[key]:0{width}d}{ext}"

    for plan in plans:
        if plan.new_name and not plan.note and plan.new_name == plan.item.name:
            plan.note = "名称已相同"
    return plans


def find_conflicts(plans: list[Plan]) -> list[str]:
    """目标名已被本批之外的文件占用时返回这些名字。"""
    batch = {os.path.normcase(plan.item.path) for plan in plans if plan.new_name and not plan.note}
    conflicts: list[str] = []
    for plan in plans:
        if plan.note or not plan.new_name:
            continue
        target = plan.target_path
        if os.path.normcase(target) in batch:
            continue
        if os.path.exists(target):
            conflicts.append(plan.new_name)
    return conflicts


def apply_plans(plans: list[Plan], stop=None, progress=None, on_item=None) -> tuple[int, int]:
    """执行改名，返回（成功数，失败数）。目标被本批其他文件占用时先让位。"""
    queued = [plan for plan in plans if plan.new_name and not plan.note]
    occupied = {os.path.normcase(plan.item.path) for plan in queued}
    total = len(queued)
    done = renamed = failed = 0

    while queued:
        if stop is not None and stop.is_set():
            break
        picked = None
        for plan in queued:
            if os.path.normcase(plan.target_path) not in occupied:
                picked = plan
                break
        if picked is None:
            for plan in queued:
                plan.note = "目标名与本批其他文件互相占用，未改名"
                failed += 1
                done += 1
                if progress:
                    progress(done, total, plan.item.name)
                if on_item:
                    on_item(plan.item)
            break

        queued.remove(picked)
        occupied.discard(os.path.normcase(picked.item.path))
        try:
            os.rename(picked.item.path, picked.target_path)
            picked.item.path = picked.target_path
            picked.item.name = picked.new_name
            renamed += 1
        except OSError as exc:
            picked.note = f"改名失败：{exc}"
            failed += 1
        done += 1
        if progress:
            progress(done, total, picked.new_name or picked.item.name)
        if on_item:
            on_item(picked.item)

    return renamed, failed


__all__ = [
    "DEFAULT_RULE", "VARIABLES", "Plan",
    "build_stem", "plan_renames", "find_conflicts", "apply_plans",
]
