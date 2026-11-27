"""子进程执行与公共异常。"""

from __future__ import annotations

import subprocess


class BoxError(RuntimeError):
    pass


def format_command(cmd) -> str:
    """日志里的命令：省略工具绝对路径，参数带空格的加引号。"""
    parts = [str(c) for c in cmd]
    if parts:
        parts[0] = parts[0].rsplit("/", 1)[-1]
    return " ".join(f'"{part}"' if " " in part else part for part in parts)


def run(cmd, cwd=None, timeout: int | None = None, log=print) -> str:
    log("$ " + format_command(cmd))
    try:
        proc = subprocess.run(
            [str(c) for c in cmd],
            check=False,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise BoxError(f"找不到命令：{cmd[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise BoxError(f"命令超时：{' '.join(cmd[:3])}") from exc

    for line in (proc.stdout or "").splitlines():
        if line.strip():
            log("  " + line.rstrip())
    for line in (proc.stderr or "").splitlines():
        if line.strip():
            log("  " + line.rstrip())
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        raise BoxError(
            f"{cmd[0]} 执行失败（{proc.returncode}）：{detail[-1] if detail else ''}"
        )
    return proc.stdout


def run_quiet(cmd, timeout: float | None = None, stderr: bool = False) -> str:
    """不打印命令和输出的执行，用于轮询设备状态。stderr=True 时一并收集（fastboot getvar 走 stderr）。"""
    try:
        proc = subprocess.run(
            [str(c) for c in cmd],
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            errors="replace",
        )
    except subprocess.TimeoutExpired as exc:
        raise BoxError(f"命令超时：{cmd[0]}（{timeout} 秒）") from exc
    if stderr:
        return f"{proc.stdout or ''}\n{proc.stderr or ''}"
    return proc.stdout


def reboot_command(cmd, timeout: float = 15) -> bool:
    """重启类命令通常不会正常返回，超时是预期行为。"""
    try:
        subprocess.run(
            [str(c) for c in cmd],
            check=False,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False
    except OSError:
        return False
    return True
