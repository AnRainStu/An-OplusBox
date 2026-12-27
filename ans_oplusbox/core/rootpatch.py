"""脱机修补：用官方 ksud 把 KernelSU / ReSukiSU 的 LKM 打进 boot / init_boot。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from . import tools
from .proc import BoxError, run

PROVIDERS = ("KernelSU", "ReSukiSU", "FinaSU")


def finasu_modules():
    for root in [*tools._frozen_tool_dirs(), tools.BIN_DIR]:
        modules = {
            p.name.removeprefix("aarch64_").removesuffix("_kernelsu.ko"): p
            for p in (root / "FinaSU").glob("aarch64_android*_kernelsu.ko")
        }
        if modules:
            return modules
    return {}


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
    init = None
    if provider == "FinaSU":
        ko = finasu_modules().get(kmi)
        if not ko:
            raise BoxError("请选择与设备完全匹配的 FinaSU ARM64 KMI")
        init = ko.with_name("aarch64_ksuinit")
        if not init.is_file() or not init.stat().st_size:
            raise BoxError("缺少同版本的 FinaSU aarch64_ksuinit")
        kmi = None
    if provider != "KernelSU" and not ko:
        raise BoxError(f"{provider} 需要指定它的 kernelsu.ko")
    if ko and (not ko.is_file() or not ko.stat().st_size):
        raise BoxError("内核模块不存在或为空")

    ksud = tools.ensure_ksud(log)
    outdir.mkdir(parents=True, exist_ok=True)
    cmd = [ksud, "boot-patch", "-b", str(image)]
    if ko:
        cmd += ["-m", str(ko)]
    if kmi:
        cmd += ["--kmi", kmi]
    if init:
        cmd += ["--init", str(init)]
    with TemporaryDirectory(dir=outdir) as tmp:
        run([*cmd, "-o", tmp], log=log, timeout=1800)
        candidates = list(Path(tmp).glob("*.img"))
        if len(candidates) != 1 or not candidates[0].stat().st_size:
            raise BoxError("ksud 未生成唯一的有效输出镜像")
        patched = outdir / f"{provider}-{candidates[0].name}"
        if patched.exists():
            raise BoxError(f"输出已存在，请先移走：{patched}")
        candidates[0].rename(patched)
    log(f"输出：{patched}")
    return PatchResult(patched, provider)


def flash(image: Path, partition: str, serial: str, log=print) -> None:
    run(
        [tools.fastboot(), "-s", serial, "flash", partition, str(image)],
        log=log,
        timeout=1800,
    )
