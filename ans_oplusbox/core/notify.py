"""桌面通知：任务在后台完成时提醒。"""

from __future__ import annotations

import html
import os
import shutil
import subprocess
import sys


def _windows_toast(title: str, message: str) -> None:
    script = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
        "ContentType = WindowsRuntime] > $null;"
        "$xml = New-Object Windows.Data.Xml.Dom.XmlDocument;"
        "$xml.LoadXml("
        f'\'<toast><visual><binding template="ToastGeneric"><text>{html.escape(title)}</text>'
        f"<text>{html.escape(message)}</text></binding></visual></toast>');"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('OPlusBox')"
        ".Show([Windows.UI.Notifications.ToastNotification]::new($xml))"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        check=False,
        capture_output=True,
        timeout=15,
    )


def notify(title: str, message: str) -> None:
    try:
        if sys.platform == "darwin":
            script = f"display notification {message!r} with title {title!r}"
            subprocess.run(
                ["osascript", "-e", script],
                check=False,
                capture_output=True,
                timeout=10,
            )
        elif os.name == "nt":
            _windows_toast(title, message)
        elif shutil.which("notify-send"):
            subprocess.run(
                ["notify-send", "-a", title, title, message],
                check=False,
                capture_output=True,
                timeout=10,
            )
    except (OSError, subprocess.TimeoutExpired):
        pass
