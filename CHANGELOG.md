# 更新日志

本文件记录 sirius-distro 的所有显著变更。

注意：本页的更新日志应当存放一些通俗显著的更新内容，而非技术更新或者内部优化，请勿搬运git log记录。


本文档格式基于 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.0.0/)，
本项目遵循[语义化版本规范](https://semver.org/spec/v2.0.0.html)。

## [Unreleased](https://github.com/57UU/sirius-distro/compare/v3.3...HEAD)

## [3.3](https://github.com/57UU/sirius-distro/compare/v3.2...v3.3) - 2026-12-30

### 新增

- system: **充电上限新增开关命令**。运行 `sudo sirius-charge-limit enable` 启用默认限充（80% 停充、75% 恢复），运行 `sudo sirius-charge-limit disable` 关闭限充并清除自定义档位。[充电设置](docs/CHARGING.md#设置充电上限)

### 变更

- kernel: **内核从 7.3.8 升级到 7.3.11**。修复关闭蓝牙时可能触发的内核异常，并合入上游对 Wi-Fi 和 Adreno GPU 驱动的稳定性修复。
- system: **常用系统工具可直接用命令名运行**。运行 `sudo sirius-test` 进行整机自检，或运行 `sudo sirius-kernel-update.py` 检查内核更新，无需输入完整路径。

### 修复

- kernel: 修复 Mesa 无法识别 Adreno 616 缓存一致性支持的问题。CPU 和 GPU 共享缓冲区时，现在可由硬件保持缓存一致。

## [3.2](https://github.com/57UU/sirius-distro/compare/v3.1.1...v3.2) - 2026-12-14

### 新增

- system: **支持设置充电上限**。在 GNOME 设置的「电源 → 充电方式」中选择「延长电池寿命」，或运行 `sudo sirius-charge-limit set 80`。默认档位为 80% 停充、75% 恢复，USB 继续供电。设置在重启后保留，默认关闭。[用法与自定义阈值](docs/CHARGING.md#设置充电上限)
- kernel: **前摄、后置主摄和副摄都支持彩色预览和拍照了**。在 GNOME 相机里，录像选 `Camera`，全分辨率拍照选带原厂调校的 [`Photo`](docs/CAMERA.md#8-原厂调校拍照)。配备 AK7374 马达的主摄还支持连续自动对焦。
- system: **内核镜像内置 Venus VA-API 驱动**，支持 H.264、HEVC Main/Main10、VP8、VP9 硬解和 H.264、HEVC Main、VP8 硬编。
- system: 一键自检加入 VA-API。安装 `ffmpeg` 后，可用 `sudo /mnt/sysmod/glue/scripts/sirius-test --vaapi --full` 实测 H.264 和 HEVC 硬编硬解。

### 变更

- rootfs: **旧系统通过 OTA 升级后**，请运行 `sudo apt install libva2 libva-drm2 vainfo` 补齐 VA-API 运行库和检测工具。用 `vainfo` 可查看支持的硬件编解码格式。使用 v3.2 源码构建的 GNOME 和 Server 镜像已预装这些软件包。[使用说明](docs/VENUS-NOTES.md#升级后使用)
- system: **蓝牙改用 MIUI 原厂固件**，控制器报告的蓝牙版本从 4.2 升至 5.0，支持低功耗蓝牙 2M、长距离编码和扩展广播。请保留原厂 `bluetooth` 分区。
- kernel: 本机所有账号都能直接使用相机，无需 `sudo` 或加入 `video` 组。
- system: GPU、IPA、功放和大部分音频、传感器固件改从原厂分区只读加载，内核镜像缩小约 9 MiB。扬声器校准改用本机出厂数据。**需要 MIUI 12.5 底包**，请保留原厂 `vendor`、`modem`、`dsp`、`bluetooth` 和本机 `persist` 分区。[固件要求](firmware/README.md)

### 修复

- system: GNOME 离线更新时也会启动传感器服务，避免传感器初始化超时导致 ADSP 重启。
- kernel: 修复蓝牙故障恢复时重新绑定驱动可能导致内核异常、蓝牙控制器消失的问题。
- kernel: 修复主摄预览视角过窄、息屏后无法启动或画面冻结的问题。
- kernel: 修复同时启动视频硬解和硬编时第二个任务失败的问题，支持 H.264 与 HEVC 硬件转码。
- kernel: 修复 Venus 在 HEVC 播放结束时卡住、VP9 退出时固件异常的问题。
- system: H.264、HEVC 和 Main10 的 VA-API 解码支持多帧排队，减少逐帧等待。已导出的画面仍会等硬件写完再交给应用。
- 构建工具: 新增可选的 Sirius 版 FFmpeg，修复 V4L2 M2M 的 Main10 解码、短片启动丢帧和非对齐尺寸编码问题。

## [3.1.1](https://github.com/57UU/sirius-distro/compare/v3.1...v3.1.1) - 2026-12-08

### 新增

- system: **内核升级支持代理下载**。运行 `sirius-kernel-update.py -p` 时，脚本直连 GitHub API 查询版本，仅在下载升级包时使用 `gh-proxy.org`。无参数运行时仍从 GitHub 直连下载。

### 变更

- system: **ADSP 库与 Wi-Fi 校准改从原厂分区只读挂载**：原厂 `dsp` 分区（`mmcblk0p65`）在开机时只读挂载到 `/mnt/sirius-dsp`，36 个原厂 ADSP 用户态库改为软链引用；Wi-Fi 校准 `board.bin` 改为软链至原厂 `modem` 分区的 `bdf_e2.bin`，上述专有固件不再随仓库与内核镜像分发，安装时请保留原厂 `dsp` 与 `modem` 分区。

## [3.1](https://github.com/57UU/sirius-distro/compare/v3.0...v3.1) - 2026-12-07

### 新增

- system: **手机端内核升级**：`sirius-kernel-update.py` 可从 GitHub 查询并下载新版本，也可用 `-f` 指定本地文件。在线升级优先使用 `.tar.xz`，其次是其他 tar 归档，最后是原始 `.img`。确认后可以立即重启或稍后手动重启来应用更新。
  在手机上运行 `sudo /mnt/sysmod/glue/scripts/sirius-kernel-update.py` 查询并准备升级。 [升级用法](docs/KERNEL-IMG-STORE.md#6-构建升级与刷机)

### 变更

- kernel: **内核升级到 7.3.8**：合入上游稳定版补丁，WiFi、蓝牙、音频、USB、文件系统等子系统带来多项 Bug 与安全修复。
- system: **原始内核镜像体积减小**：实测原始 ext4 镜像从 384 MiB 降至约 135 MiB。基带、音频 DSP、计算 DSP 和视频固件改从手机的原厂 `modem` 分区只读加载，安装时请保留该分区的原厂内容。

### 修复

- kernel: **USB 实时输入功率不再显示为 0**：修复充满电或未处于电池充电状态时，`pm660-charger` 和 `sensors` 把 USB 输入电压、电流直接显示为 0 的问题，只要插着电源即可实时查看输入功率。
- kernel: **USB-C 大电流与 PD 限流真正生效**：修复切换到 Type-C 协商大电流或设置输入限流时硬件未脱离 500mA 默认模式的问题，支持按 PD 协商结果进入大电流供电（受线材压降影响时仍由硬件 AICL 自动保护）。
- kernel: **音频后台服务稳定启动**：修复音频 DSP 服务启动后反复退出、自动重启的问题。
- system: **离线重启后可恢复时间**：RTC 初始化后，用系统自带的时间同步服务恢复上次保存的时间，联网后继续通过 NTP 校准。
- system: **开关机报错修复**：SIM 热插拔监视器在基带就绪后启动，关机时模块目录可正常卸载。同时修复音频规则、日志目录和 USB/WiFi 配置的开机告警。
- system: **环境光与距离传感器可用**：环境光传感器现可正常读取实时照度（Lux）；距离传感器已完成用户态解包适配，可正常上报远近状态（`FAR` / `NEAR`）。

## [3.0](https://github.com/57UU/sirius-distro/compare/v2.1...v3.0) - 2026-11-22

### 新增

- system: **一键硬件自检**：`sudo /mnt/sysmod/glue/bin/sirius-test` 会快速检查系统分区、各设备服务、固件、传感器、音频、显示、输入、WiFi、蓝牙、Modem、电池和 zram 等；`--full` 额外检查依赖外设状态的项目（如 PD 充电器）。
- kernel: **内置麦克风可用**：启用 LPI 引脚控制器并补齐音频路由，底部与顶部内置麦克风现在可以正常录音。
- system: **听筒可用**：在 ALSA UCM2 配置中补齐听筒（Earpiece）路由，现在可以通过听筒发声并支持与扬声器切换。
- kernel: **Type-C 无源模拟耳机自动识别与输出**：修补 PM660 Type-C 驱动支持 `DFP_RA_RA` 音频配件检测并扩展 `gpio-sbu-mux` 切换模拟开关，插上小米原装无源 Type-C 转接线后可自动识别 `Headset Jack` 并通过内置放大器输出立体声。

### 变更

- kernel: **内核升级到 7.3.5**：包含多项安全性与 Bug 修复。
- system: **内核/设备相关服务移入 system 分区**：音频、蓝牙、WiFi、Modem、zram、传感器等随内核走的服务与配置改由 system 分区提供，rootfs 更干净。以后内核/驱动相关更新只需重刷 system；**本次升级需要一次性重刷 rootfs + system**。
- rootfs: **镜像瘦身**：GNOME 版不再携带约 394M 的重复设备固件，固件统一由 system 分区提供。
- system: **无线管制数据库内置**：开机加载后 WiFi 按实际国家码工作。
- system: **默认无线监管域锁定为 CN**：开机即默认启用中国区无线信道与功率规则，无需等连上路由器后再切换。

### 修复

- system: **传感器恢复**：加速度计、磁力计、指南针恢复可读；光线和距离传感器仍不可用（硬件/Sensor Core 未注册）。
- rootfs: **开机后没有声音、只剩「Dummy Output」**：声卡出现得比开机音频脚本早，系统音频服务在喇叭通路打开前就探测了声卡，失败后又不会自己重试。现在喇叭通路打开后会强制重新探测一次，开机即有正常扬声器输出。
- kernel: **电量校准优化**：内核会读电池上的 batt-id 电阻，自动选择 ATL（68kΩ）或 Coslight（100kΩ）电芯对应的电池曲线并加载，电量百分比和充放电估算更准确。
- rootfs.gnome: **电源键锁屏/灭屏更稳定**：修复锁屏界面按电源键会先闪一下桌面、以及连按后偶尔无法再次锁屏的问题。
- kernel: **视频硬编 EOS 收尾修复**：修复 Venus 编码器驱动拦截零地址 EOS 包导致 `ffmpeg` 在 drain 收尾阶段卡死的问题（非 32 对齐高度如 720p 在 `ffmpeg` 侧仍需加 `-vf pad` 补齐）。

## [2.1](https://github.com/57UU/sirius-distro/compare/v2.0...v2.1) - 2026-10-23

### 新增

- kernel: **USB-C 完整协议栈**：系统现在会自己认角色——插电脑自动当网卡（RNDIS 照旧），插 OTG 头自动切成主机并给外接设备供电。支持 PD 的充电器会自动协商 9V 档。
- kernel: **充电温度保护**：电池温度升高会自动逐级降低充电电流（40°C 起降档，48°C 以上只充 0.5A，55°C 或 0°C 以下直接停充），温度降回来自动恢复，不再一直按满速充。
- rootfs: **蓝牙**：蓝牙芯片偶发固件崩溃导致蓝牙打不开时，系统现在会自动恢复，约 30 秒内恢复。
- rootfs: **蜂窝网络（4G 上网）**：插入 SIM 卡即可通过移动网络上网，无需手动配置——系统会自动识别运营商并选择APN。当前仅支持单张 SIM 卡。
- kernel: **振动马达**：震动器现在可用了，应用通过系统标准的震动接口就能触发。
- kernel: **红外遥控**：手机顶部的红外发射器可用了，可以当遥控器发码（只支持发射，不支持接收）。
- rootfs: **传感器**：加速度计、陀螺仪、磁力计和指南针现在能读了；光线和距离传感器暂不可用。
- kernel: **后置摄像头能出图了**：Sony IMX363 主摄已适配，系统自带「快照」和普通 V4L2 应用
  都能拿到画面，640x480 / 720p / 1080p 预览约 30 fps；前摄与后置副摄暂不支持。
  注意：目前很不稳定——连续预览或录制约 1 分钟后画面会彻底停住，只能重启恢复；
  曝光和白平衡也未标定，室内灯光下亮度和颜色会缓慢漂移。
- boot: **UEFI 启动**：开机默认走 EFI 直启，失败自动回落到原来的 extlinux 启动。

### 变更

- kernel: **内核升级到 7.3**：底座从 7.2.3 前移到上游 Linux 7.3，sirius 驱动与补丁已同步合入，真机验证开机、WiFi、显示、Modem 正常。
- rootfs: **图形驱动默认用新版**：镜像现在默认安装 trixie-backports 里的 Mesa。OpenGL 应用比之前快约 15%，Vulkan 基本不变。
- rootfs.gnome: **息屏与锁屏全面回归 GNOME 原生**：移除了旧版的自制电源管理和背光组件，
  「设置 → 电源 → 屏幕空白」现在真正生效，空闲后自动锁屏、灭屏、按键唤醒
  全部按 GNOME 标准行为工作。
- rootfs.gnome: **电源键改为「按一下锁屏息屏」**：亮屏时按一下立即锁屏并息屏；灭屏时按一下点亮屏幕回到锁屏界面；长按仍为硬件关机。电源键不会再触发「60 秒后自动关机」的确认框。
- boot: **默认启动改为 EFI 优先**：启动菜单新增 `Boot EFI` 项；`kernel.img` 的 `/boot` 下新增 `efi/BOOTAA64.EFI`。

### 移除

- kernel: **NFC 支持已移除**：确认 sirius 没有这颗设备，删掉了设备树里的 NFC 节点。
- rootfs: 删掉了用户态的「伪自动」USB 角色跟随（`sirius-usb-bind` 及其 systemd 服务、udev 规则）。现在内核自己认线，它留着只会和内核抢角色、抢 OTG 供电。
- rootfs: `sirius-otg` 的 `on`/`off`/`auto` 一并删除 ——角色和 OTG 供电都由内核按线缆状态自动处理，脚本只剩 `status`/`watch` 两个只读诊断命令。
- rootfs: **移除** **`sirius-reboot`**：它的 fastboot 模式进的是 U-Boot 自带 fastboot，USB 支持不完善，很容易卡在 U-Boot 里，只能长按电源冷启动恢复。刷机请用「音量下 + 电源」进原厂 fastboot；需要启动菜单时开机按音量键打断 autoboot。

### 修复

- **server 版电源键和触摸恢复正常**：振动马达驱动多出一个输入设备，把原来的 event 编号整体挤后一位，Orbital 还在抓旧的 `event0`/`event3`。现在输入设备统一用按设备名生成的固定节点（`/dev/input/sirius-*`），以后新增设备也不会再错位。
- **OTG 外设不再「亮一下又断」**：插鼠标、U 盘时系统会持续给外设供电，不会再出现插上瞬间通电、随后掉电、外设一直认不出来的情况。
- **电量不再卡在 99%**：充满时能正常显示 100%。
- **USB-C 充电电流跟随协商结果**：充电器不再自己按「普通 USB 口」猜一个 500mA 限流，而是按谈下来的电流充。
- gnome version:锁屏状态下按电源键现在会立即息屏，息屏后触摸屏不再误触界面，锁屏界面唤醒后不再黑屏。

## [2.0](https://github.com/57UU/sirius-distro/compare/v1.3.2...v2.0) - 2026-10-17

> 本次更新重做了引导方式，**升级必须换刷机流程**，请先读完「变更」中的破坏性变更条目。

### 新增

- **U-Boot 启动链**：设备改由 U-Boot 引导，从 system 分区读取内核、initrd 与设备树。
- **重启模式**：新增 `sirius-reboot`，可重启进 fastboot 或启动菜单。
- **自定义开机 logo**：新增可选的 `boot-logo/`。
- **固件**：新增视频编解码、Modem/IPA、CDSP 固件。
- **电源键服务**：新增 sirius-powerd（gnome版专属），独占电源键，
  按一下翻转 OLED（只写 brightness），60 秒无操作自动灭屏；GNOME 退出灭屏链。

### 变更

- **破坏性变更：引导方式更换**。ABL 直启退役，改用 U-Boot。
- **破坏性变更：内核与固件改存 system 分区**。产物镜像改名 `kernel.img`，
  刷写命令由 `fastboot flash vendor ...` 改为 `fastboot flash system ...`；
  `vendor` 分区不再参与启动。
- **刷机流程调整**：从 Release 下载 `boot.img`、`kernel.img` 与 rootfs 三个镜像依次刷入；只换内核时仅刷 system。
- **硬件支持状态更新**：视频解码可用，视频编码部分可用（ffmpeg 会段错误），Modem/IPA 可用。
- 5GHz WiFi 的 BDF 固件换成与手机实测一致的版本。
- WiFi 改用持久化的出厂 MAC，不再随机化，避免 DHCP 与路由器绑定失效。
- rootfs 构建的默认 apt 源改为清华镜像。
- **开机更快**：系统服务改为并行启动，开机就绪 7.5s→5.9s。
- **内核版本号固定**：`uname -r` 恒为 `7.2.3-sdm670+`，不再随构建变化。
- 子模块更新：`kernel/linux-sirius`、`orbital/orbital-src`；新增 `uboot` 子模块。

### 移除

- 移除 ABL 直启方案及其构建脚本。
- vendor 分区不再用于存放内核模块与固件。
- 移除 snd\_soc\_sm8250 的 modprobe 黑名单（实际声卡驱动是 sdm660-int，黑名单打空）。

### 修复

- 出厂 MAC 地址持久化并保持稳定，此前重启后会变化并导致 IP 漂移。
- USB 网卡识别更稳定。
- 修复开机阶段的 dmesg 报错。
- gnome版本:修复电源键行为：之前按电源只会进出 suspend 空转（多按几次才亮），
  现在按一下灭/亮即时翻转；托盘锁屏后按电源可唤醒。
- 修复 5GHz WiFi 与 USB host 模式的相关问题。
- **关机更快**：关机耗时从 25 秒以上缩短到 5 秒左右。

### known issue

GNOME Version: 目前的电源键方案有点别扭，体验也不是很好
