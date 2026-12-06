"""日志分级：给界面上的成功/失败/警告上色。"""

from __future__ import annotations

BAD = ("✗", "失败", "错误", "error", "failed", "cannot", "无法", "超时", "denied")
WARN = ("⚠", "警告", "warning", "注意")
GOOD = ("✓", "成功", "完成", "finished", "done", "okay", "ok")


def classify(line: str) -> str:
    """返回 "bad" / "warn" / "ok" / ""。"""
    text = line.strip().lower()
    if not text:
        return ""
    # Bootloader 不实现 is-logical，fastboot 探测 super 失败是正常回退，不是刷写错误
    if "fetching super" in text or "failed to fetch first" in text:
        return "warn"
    if any(word in text for word in BAD):
        return "bad"
    if any(word in text for word in WARN):
        return "warn"
    if any(word in text for word in GOOD):
        return "ok"
    return ""
