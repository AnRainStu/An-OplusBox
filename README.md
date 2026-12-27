# An's OPlusBox

面向 OPlus（OPPO / 一加 / realme）和小米设备的 Android 桌面工具箱，使用 Python + PySide6，支持 Windows、Linux 与 macOS。

> **1.1 预览版**：小米线刷、Super 修复、EDL 和 FinaSU 尚未通过真机验证。请先备份数据，准备同机型完整固件。模拟检查无法确认设备、分区表或引导程序是否兼容。稳定版 1.0 不含这些新功能。

灵感与功能参考 [紫罗兰工具箱 VioletToolBox](https://github.com/Smart-Paocai/VioletToolBox)（GPL-3.0，Windows），本项目独立实现，不包含其代码。

![雾蓝主题 · 等待设备连接](docs/home-dark.png)

[浅色主页](docs/home-light.png) · [小米可视刷写（模拟数据）](docs/flash-light.png) · [界面设计说明](DESIGN.md)

## 下载（免安装）

在 [Releases](https://github.com/AnRainStu/An-OplusBox/releases) 选择对应系统的完整压缩包。1.1 预览包内含 Python、PySide6、adb、fastboot、scrcpy、QDL、ksud 及 FinaSU ARM64 组件。请保留解压后的目录结构。设备驱动、固件和授权 Firehose 需自行准备。

- **Linux x64**：`AnsOPlusBox-linux-x64.tar.gz`，解压后运行 `AnsOPlusBox/AnsOPlusBox`。
- **Windows x64**：`AnsOPlusBox.zip`，解压后运行 `AnsOPlusBox.exe`。
- **macOS Apple Silicon**：`AnsOPlusBox-macos-arm64.zip`，解压后打开 `AnsOPlusBox.app`（首次右键 → 打开）。
- **macOS Intel**：`AnsOPlusBox-macos-x64.zip`，同上。

macOS 包的主程序以 macOS 11 为最低目标，使用 PySide6 6.7.3。Intel 和 Apple Silicon 均无需 Homebrew。应用采用临时签名，未经 Apple 公证。请先核对来源和校验值；如系统拦截，可在「系统设置 → 隐私与安全性」查看提示。旧 macOS 对各附带工具的兼容性仍需实测。

Linux 包在 CachyOS（glibc 2.44）上构建；很老的发行版可能缺所需 glibc，建议用源码方式运行。

## 功能

| 模块 | 状态 |
|---|---|
| 雾蓝雨窗界面、全局设备选择、跟随系统 / 浅色 / 深色 | 刷写时锁定目标设备；设备断开后不会自动改刷另一台 |
| 动效 + 刷机 / 解包进度条 + 彩色日志（成功绿 / 失败红） | 可用 |
| 完成提示：右下角浮层 + 系统通知（窗口在后台时）；日志可复制/清空；窗口大小与日志高度记忆 | 可用 |
| 主页：设备信息、快捷重启、槽位切换 | 多台设备连接时在侧栏按序列号选择 |
| 投屏 | 独立侧栏入口，支持分辨率、帧率预设和声音转发 |
| OPlus 刷机：可选分区、payload 解包 | 可用（FastbootD 刷普通分区，modem 最后回 Bootloader；普通 / 强力线刷 / AB 通刷 / 可选清数据 / ARB 提醒） |
| ARB 熔断检测：当前设备 / 固件镜像 / 两者对比 | 可用（设备侧需要 Root） |
| 小米可视刷写 | 预览 TGZ 或目录中的 Fastboot 操作，按脚本顺序执行勾选项 |
| Super 真死修复 | 从原厂模板生成、导出或写入空 Super 元数据 |
| EDL 刷写 | 独立侧栏入口，导入 RawProgram，选区后用 QDL 模拟检查和写入 |
| Root 修补 | KernelSU、ReSukiSU（自备 .ko）、FinaSU（选 ARM64 KMI）；支持联网获取管理器 APK |
| 应用管理：默认只列桌面应用，底层包/overlay 过滤，冻结、卸载、清数据、提 APK、装 APK | 可用 |
| 文件管理：本地 + 设备双栏（ADB）、MTP 已挂载卷浏览 | 可用 |
| 解包镜像：boot / init_boot / vendor_boot / payload / OTA，可只解指定分区 | 可用 |
| 数据备份 | Beta：按应用备份 / 还原 APK 与 `/data` 数据，需要 Root；还原会覆盖应用现有数据 |

## 刷机前核对

- **小米**：默认读取 `flash_all_except_storage.sh` 或 `.bat`；清数据模式读取 `flash_all`。仅解析支持的操作，不直接运行脚本，不自动回锁，也不重写 `_ab` 为单槽。按 Bootloader 的 `product` 和固件声明的 `anti` 校验；双方未声明版本时无法判断降级安全。保留数据脚本也可能擦除 `boot`、`sec` 等分区，务必逐行核对。
- **Super**：需要 `super_def*.json` 及其引用的模板，或未压缩的单块设备 LP 模板。核对原厂 Bootloader 代号和 Super 容量。写入会移除所有槽位的逻辑分区记录，完成后必须刷入完整系统，切勿直接重启。无法进入已解锁 Bootloader 的设备不能使用该功能。
- **EDL**：自行提供匹配且获授权的 `.elf` / `.mbn`，选择 UFS 或 eMMC，导入与镜像同目录的 `rawprogram*.xml`。按唯一的 9008 序列号选择设备。仅处理固定扇区、文件偏移为零的 `program`，跳过空项、标记为 GPT 的条目、部分敏感分区和会触发 QDL 自动修改启动 LUN 的 `xbl`、`xbl_a`、`sbl1`。不支持 Patch、擦除、自动重启或绕过授权。标签过滤不能验证物理地址，请核对每个 LUN、起始扇区和长度。
- **FinaSU**：使用同版本的 `aarch64_ksuinit` 和 ARM64 内核模块。必须手动选择与设备一致的 KMI；生成镜像不代表一定能开机。管理器安装失败时检查手机 Download 目录。

## 源码运行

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

打包阶段联网获取 Google platform-tools 和以下发布资产，后四项按 GitHub 提供的 SHA-256 校验：
[scrcpy 5.2](https://github.com/Genymobile/scrcpy/releases/tag/v5.2)、
[QDL 2.9.1](https://github.com/qualcomm/qdl/releases/tag/v2.9.1)、
[KernelSU 3.3.2](https://github.com/tiann/KernelSU/releases/tag/v3.3.2)、
[FinaSU 2.2.0](https://github.com/LyraVoid/FinaSU/releases/tag/v2.2.0)。第三方工具适用各自的许可。
源码用户可将这些工具放入「关于」所示的工具目录。投屏不会自动下载依赖；完整包可离线投屏和修补。主动更新工具、获取管理器 APK 仍需要网络。

主题默认跟随系统，左下角「自动 / 浅色 / 深色」按钮切换并记住；日志面板可以折叠。
「自动」在 niri / sway 这类没有 Qt platform theme 的环境下，会依次读 XDG portal 的
`color-scheme`、`gsettings`（color-scheme / gtk-theme）和 `GTK_THEME`，每 5 秒同步一次系统切换。动效可以用环境变量关掉（低配机或远程桌面）：

```bash
AN_OPLUSBOX_NO_ANIMATION=1 .venv/bin/ans-oplusbox
```

退出：侧栏底部「退出」按钮，或 `Ctrl+Q`（macOS 为 `⌘Q`）；刷写期间禁止退出。

源码启动时如缺少 `ksud`，首次修补会联网获取。
KMI 默认从镜像里自动识别；识别失败时在「Root 修补」页手动选对应 `android14-6.1` 之类的 KMI。

Linux 下 adb/fastboot 认不到手机，加一条 udev 规则（Arch/CachyOS 一般已带）：

```bash
echo 'SUBSYSTEM=="usb", ATTR{idVendor}=="22d9", MODE="0666"' | sudo tee /etc/udev/rules.d/51-android.rules
sudo udevadm control --reload && sudo udevadm trigger
```

（一加/OPPO 的 vendor id 是 `22d9`；realme 也是。）

## 注意

- 刷机可能清除数据或导致设备无法启动。OPlus 通用镜像目录没有可靠机型标识，需自行确认固件来源。
- ARB 设备侧读的是 `xbl_config_<slot>`（需要 shell 的 Root 权限，Fastboot 模式读不了）；算法同
  [koaaN/arbextract](https://github.com/koaaN/arbextract)。联发科（天玑）设备没有这个机制。
- OPlus 解包支持 payload.bin 和 OTA ZIP；暂不支持 `.ofp` / `.ops`。
- 强力线刷和 AB 通刷会删除两槽中所选镜像对应的逻辑分区，并清理本次不刷入的 `my_*`、`mi_ext*` 残留逻辑分区，再分别在 A 槽或另一槽重建。可能导致两套系统都无法启动。

License: GPL-3.0-only

## 链接

- GitHub: https://github.com/AnRainStu/An-OplusBox
