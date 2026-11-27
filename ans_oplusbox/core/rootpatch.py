"""脱机修补：用官方 ksud 把 KernelSU / ReSukiSU 的 LKM 打进 boot / init_boot。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import tools
from .proc import BoxError, run

PROVIDERS = ("KernelSU", "ReSukiSU")


@dataclass
class PatchResult:
    image: Path
    provider: str


def supported_kmis(log=print) -> list[str]:
    """ksud 自带的 KMI 列表，例如 android14-6.1。"""
    out = run(
        [tools.ensure_ksud(log), "supported-kmis"], log=lambda _: None, timeout=60
    )
    values = []
    for line in out.splitlines():
        if "/" in line:
            kmi = line.split("/", 1)[1].strip()
            if kmi and kmi not in values:
                values.append(kmi)
    return values


def patch(
    image: Path,
    outdir: Path,
    provider: str = "KernelSU",
    ko: Path | None = None,
    kmi: str | None = None,
    log=print,
) -> PatchResult:
    image, outdir = Path(image), Path(outdir)
    if not image.is_file():
        raise BoxError(f"镜像不存在：{image}")
    if provider not in PROVIDERS:
        raise BoxError(f"不支持的 Root 方案：{provider}")
    if provider != "KernelSU" and not ko:
        raise BoxError(f"{provider} 需要指定它的 kernelsu.ko")

    ksud = tools.ensure_ksud(log)
    outdir.mkdir(parents=True, exist_ok=True)
    cmd = [ksud, "boot-patch", "-b", str(image), "-o", str(outdir)]
    if ko:
        cmd += ["-m", str(ko)]
    if kmi:
        cmd += ["--kmi", kmi]
    run(cmd, log=log, timeout=1800)

    candidates = [p for p in outdir.glob("*.img") if p.resolve() != image.resolve()]
    if not candidates:
        raise BoxError("ksud 没有生成输出镜像")
    patched = max(candidates, key=lambda p: p.stat().st_mtime)
    log(f"输出：{patched}")
    return PatchResult(patched, provider)


def flash(image: Path, partition: str, serial: str, log=print) -> None:
    run(
        [tools.fastboot(), "-s", serial, "flash", partition, str(image)],
        log=log,
        timeout=1800,
    )
