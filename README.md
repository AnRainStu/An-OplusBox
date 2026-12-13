# An's OPlusBox

OPlus（OPPO / 一加 / realme）设备刷机与玩机工具箱，Python + PySide6，支持 Windows、Linux 与 macOS。

灵感与功能参考 [紫罗兰工具箱 VioletToolBox](https://github.com/Smart-Paocai/VioletToolBox)（GPL-3.0，Windows），本项目独立实现，不包含其代码。

## 下载（免安装）

到 [Releases](https://github.com/AnRainStu/An-OplusBox/releases) 下载，目标机器不需要 Python 或 PySide6，
也不需要单独装 adb / fastboot（platform-tools 已打进包内）：

- **Linux x64**：`AnsOPlusBox-linux-x64.tar.gz`，解压后运行 `AnsOPlusBox/AnsOPlusBox`。
- **Windows x64**：`AnsOPlusBox.zip`，解压后运行 `AnsOPlusBox.exe`。
- **macOS Apple Silicon**：`AnsOPlusBox-macos-arm64.zip`，解压后打开 `AnsOPlusBox.app`（首次右键 → 打开）。
- **macOS Intel**：`AnsOPlusBox-macos-x64.zip`，同上。

macOS 包要求 **macOS 11+**，兼容包使用 PySide6 6.7.3（6.12 需要 macOS 14+）。
没有 Apple 公证；若提示“无法验证开发者”或“此软件需要更新”，右键应用选「打开」，
或在终端执行：

```bash
xattr -dr com.apple.quarantine /Applications/AnsOPlusBox.app
```

Linux 包在 CachyOS（glibc 2.44）上构建；很老的发行版可能缺所需 glibc，建议用源码方式运行。

## 功能

| 模块 | 状态 |
|---|---|
| 液态玻璃界面 + **深色模式**（跟随系统 / 浅色 / 深色） | 可用 |
| 动效 + 刷机 / 解包进度条 + 彩色日志（成功绿 / 失败红） | 可用 |
| 完成提示：右下角浮层 + 系统通知（窗口在后台时）；日志可复制/清空；窗口大小与日志高度记忆 | 可用 |
| 主页：设备信息、设备选择、快捷重启/工具、投屏 | 可用 |
| OPlus 刷机：可选分区、payload 解包 | 可用（FastbootD 刷普通分区，modem 最后回 Bootloader；普通 / 强力线刷 / AB 通刷 / 可选清数据 / ARB 提醒） |
| ARB 熔断检测：当前设备 / 固件镜像 / 两者对比 | 可用（设备侧需要 Root） |
| Root 修补：KernelSU（自动）、ReSukiSU（自备 .ko），刷完可一键装管理器 APK | 可用，走官方 `ksud boot-patch` |
| 应用管理：默认只列桌面应用，底层包/overlay 过滤，冻结、卸载、清数据、提 APK、装 APK | 可用 |
| 文件管理：本地 + 设备双栏（ADB）、MTP 已挂载卷浏览 | 可用 |
| 解包镜像：boot / init_boot / vendor_boot / payload / OTA，可只解指定分区 | 可用 |
| 数据备份 | Beta：按应用备份 / 还原 APK 与 `/data` 数据，需要 Root；还原会覆盖应用现有数据 |

## 运行

Linux / macOS：

```bash
cd AnsOPlusBox
./start.sh
```

`start.sh` 首次运行会自动建 `.venv` 并安装依赖，之后直接启动；也可以手动：

```bash
python3 -m venv .venv && .venv/bin/pip install -e . && .venv/bin/ans-oplusbox
```

Windows（10 / 11，64 位）：

```bat
start.bat
```

双击或命令行运行均可，同样首次自动建 `.venv` 并安装依赖。手动方式：

```bat
py -3 -m venv .venv
.venv\Scripts\python -m pip install -e .
.venv\Scripts\python -m ans_oplusbox
```

Windows 需要 [Python 3.11+](https://www.python.org/downloads/)（安装时勾选 Add to PATH）；
手机用 USB 连接后，若 adb 认不到设备，安装一加/OPPO 官方 USB 驱动或 Google USB Driver。
Windows 的 MTP 卷不走文件路径，请在资源管理器里打开手机，或直接用应用内的 ADB 文件管理。

想直接用打包好的 exe：推 `v*` 标签或手动运行 `Build Windows` 工作流，
GitHub Actions 会在 Windows 上构建 `AnsOPlusBox` 并附到 Release（本机没有 Windows 环境，未在真机验证过打包产物）。

### 打包免安装版（PySide6 一起打进去）

Linux：

```bash
./packaging/build-linux.sh
```

输出 `dist/AnsOPlusBox/`，整个目录拷走就能运行；同时生成 `dist/AnsOPlusBox-linux-x64.tar.gz` 方便分发。
目标机器不需要装 Python 或 PySide6。

Windows：

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build-windows.ps1
```

输出 `dist\AnsOPlusBox\AnsOPlusBox.exe`，同样自带 PySide6。

macOS：

```bash
./packaging/build-macos.sh
```

输出 `dist/AnsOPlusBox.app` 和 `dist/AnsOPlusBox-macos-<arch>.zip`。

依赖：打包版自带 `adb` / `fastboot`（platform-tools）和 PySide6；源码方式运行时，
缺失的 adb / fastboot 会自动下载 platform-tools，首次点「投屏」会自动装 scrcpy。

scrcpy 自动安装的来源是官方发布包：

- Linux x86_64：`scrcpy-linux-x86_64-*.tar.gz`
- macOS Intel / Apple Silicon：`scrcpy-macos-x86_64-*.tar.gz` / `scrcpy-macos-aarch64-*.tar.gz`
- Windows x86_64 / ARM64：`scrcpy-win64-*.zip` / `scrcpy-winarm64-*.zip`

不需要 Homebrew。macOS 官方新版要求 macOS 11+；更老的 Intel 机器装不上时，`关于` 页会提示改用
MacPorts（`sudo port install scrcpy`）或旧版本。Linux arm64 等没有官方包时，会通过系统包管理器
（pacman/apt/dnf/zypper，图形授权走 pkexec）安装。

主题默认跟随系统，左下角「自动 / 浅色 / 深色」按钮切换并记住；日志面板可以折叠。
「自动」在 niri / sway 这类没有 Qt platform theme 的环境下，会依次读 XDG portal 的
`color-scheme`、`gsettings`（color-scheme / gtk-theme）和 `GTK_THEME`，每 5 秒同步一次系统切换。动效可以用环境变量关掉（低配机或远程桌面）：

```bash
AN_OPLUSBOX_NO_ANIMATION=1 .venv/bin/ans-oplusbox
```

退出：侧栏底部「退出」按钮，或 `Ctrl+Q`（macOS 为 `⌘Q`）；刷机/修补任务运行时退出会先确认。

Root 修补需要网络：首次使用时下载 KernelSU 官方 `ksud`，修补过程全部在本机完成。
Windows 版使用官方的 `ksud-x86_64-pc-windows-gnu.exe`，只支持 64 位 x86 Windows。
KMI 默认从镜像里自动识别；识别失败时在「Root 修补」页手动选对应 `android14-6.1` 之类的 KMI。

Linux 下 adb/fastboot 认不到手机，加一条 udev 规则（Arch/CachyOS 一般已带）：

```bash
echo 'SUBSYSTEM=="usb", ATTR{idVendor}=="22d9", MODE="0666"' | sudo tee /etc/udev/rules.d/51-android.rules
sudo udevadm control --reload && sudo udevadm trigger
```

（一加/OPPO 的 vendor id 是 `22d9`；realme 也是。）

## 注意

- 刷机、解锁、回锁会清数据或变砖。工具只负责执行命令，不做机型校验。
- ARB 设备侧读的是 `xbl_config_<slot>`（需要 shell 的 Root 权限，Fastboot 模式读不了）；算法同
  [koaaN/arbextract](https://github.com/koaaN/arbextract)。联发科（天玑）设备没有这个机制。
- 功能范围只做上面列表里的 8 项：不做 EDL/9008、Super 修复、ROM 下载、模块专区、降级助手、Root 隐藏、数据备份。
- 只支持 payload.bin / OTA zip 里的镜像；OPPO 官方 `.ofp` / `.ops` 包暂不支持（可用 `oppo_decrypt` 先解）。
- 强力线刷和 AB 通刷会删除两槽中所选镜像对应的逻辑分区，并清理本次不刷入的 `my_*` 占位分区，再分别在 A 槽或另一槽重建；类原生 ROM 需要这一步才能腾出 `super` 空间。确认提示后才执行。
- EDL（9008）刷写、Super 修复暂不包含；Linux 可用 `qdl` / `bkerler/edl`，macOS 建议虚拟机或 Windows 主机。
- macOS 上 `scrcpy` 需要通过 Homebrew 安装；MTP 需要 Android File Transfer，建议直接用 ADB 模式。

License: GPL-3.0-only

## 链接

- GitHub: https://github.com/AnRainStu/An-OplusBox
