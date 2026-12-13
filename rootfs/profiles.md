# rootfs 构建（两口味，同基座）

## 底包下载（用最新）

`SIRIUS_BASE` 要一棵纯净 trixie arm64 树：去
`https://images.linuxcontainers.org/images/debian/trixie/arm64/default/`
找日期最新的目录，下载里面的 `rootfs.tar.xz`
以 root 解开即用：

```bash
sudo tar -xpJf rootfs.tar.xz -C /path/to/base   # 必须 root 解，属主不能展平
sudo SIRIUS_BASE=/path/to/base ./build-server.sh
```


## 公用基座（两口味完全相同）


1. `rootfs/sirius-device.sh`（被各 build-*.sh source）：`SIRIUS_USER/PASS`（默认 `u57u`/`1234`，uid 1000，sudo 免密，首次开机后改密码）、`SIRIUS_GROUPS`（默认 `video,audio,render,input`）、`SIRIUS_AUDIO_PKGS`（`alsa-utils + alsa-ucm-conf`）；函数 `sirius_overlay`（`overlay/` 烤入、`.ssh` 骨架；设备层可执行文件/私有库/rmtfs partlabel 软链都在 `glue/` 随 system 分区走）、`sirius_netconf`（主机名 `sirius`、RNDIS usb0 静态 `172.16.42.1/16`）、`sirius_apt_mirror`（强制切 CERNET 镜像，`SIRIUS_MIRROR` 可改地址）。改通用逻辑改这里；flavor 私有留在各脚本。
2. `overlay/`：两个口味都会 `cp -a` 进 `/`（发行版配置：sysctl、logind、NetworkManager、console-setup，以及 `orbital.service`、用户工具脚本、4 行 glue 转发 stub）。**设备/kernel 耦合的 unit、脚本、udev 规则、模块加载、UCM 已迁到仓库根 `glue/`，由 `./build.sh kernel` 打进 system 分区**（见 docs/KERNEL-IMG-STORE.md），改设备行为不用再重刷 rootfs。`orbital.service` 只有 server 口味会 enable。
3. 共同软件包：`$SIRIUS_BASE_PKGS`（openssh/NM/bluez/rmtfs/tqftpserv/qrtr-tools/pipewire/wireplumber/`$SIRIUS_AUDIO_PKGS`/`$SIRIUS_VULKAN_PKGS`（Turnip 认 Adreno 615，备用；Orbital 暂不切后端；Mesa 默认取 trixie-backports，`SIRIUS_MESA_BACKPORTS=0` 可退回 trixie 自带版本）/timesyncd/resolved/e2fsprogs 等，定义在 sirius-device.sh），各口味只加自己的（server：evtest/rfkill/auditd/kbd + Qt 运行库；gnome：gnome-core/gdm3）；共同 enable：`$SIRIUS_BASE_UNITS`（ssh/networkd/rmtfs/tqftpserv/蓝牙/NM/MM 等发行版单元，定义在 sirius-device.sh；设备/kernel 耦合单元由 system 分区 glue 的 `units.enable` 提供），各口味只加自己的（server：orbital；gnome：gdm）；时区 `Asia/Shanghai`。

基座设备能力：modem/WLAN 固件（在 system 分区，rootfs 不含固件）、`pd-mapper`、rmtfs/tqftpserv、wifi-shutdown、ADSP 不恢复规则、sysrq、wlan0 命名+固定 MAC、蓝牙 UART 自加载+固定地址、RNDIS usb0 静态地址（见 docs/STABLE-MAC.md）；音频基线：用户进 audio 组（/dev/snd 属主 root:audio，否则用户态报 no soundcards）、`sirius-audio-init` 开机挂 Speaker 路由（见 docs/AUDIO-BRINGUP.md §6）。

`$SIRIUS_BASE_PKGS` 包含 `libva2`、`libva-drm2` 和 `vainfo`，配合 system 镜像内的 Venus 驱动即可检查 VA-API 能力。
实际编解码自检需另装 `ffmpeg`，详见 [视频测试说明](../docs/VENUS-NOTES.md#升级后使用)。

两种 rootfs 默认安装 `libcamera-ipa` 和 `libspa-0.2-libcamera`。为支持随色温变化的色彩矩阵，构建时为 libcamera 和 PipeWire 同时优先选择 trixie-backports，避免混用不兼容的插件。设 `SIRIUS_CAMERA_BACKPORTS=0` 可使用 trixie 的黑电平调校，Mesa 版本仍由 `SIRIUS_MESA_BACKPORTS` 独立控制。配置文件的生成和旧设备升级方法见[相机预览](../docs/CAMERA.md#libcamera-彩色预览流)。

## 两口味差异（只差上层）

```text
build-server.sh  无头 + Orbital（当前主线）：multi-user，无桌面；
                 加装 evtest/rfkill/auditd/kbd + Qt 运行库，烤入 orbital-pkg/。
build-gnome.sh   GNOME 桌面（GDM 自动登录）：加装 gnome-core/gdm3；
                 GDM 自动登录 u57u；mask suspend 全套。
```

电源键/息屏（见 docs/POWER.md、docs/SERVER-MODE.md）：
- server：Orbital 内建 idle 计时 + 自己抓 KEY_POWER（设置→Screen Off Time
  可调），背光走 `sirius-screen`。
- gnome：整条链路是 GNOME 原生的——`idle-delay`（默认 120s）到点先锁屏再
  让 mutter KMS 灭屏，任意输入唤醒回锁屏界面；电源键由 gsd 接管，
  短按弹 shell 关机对话框，长按 PMIC 硬关机。userspace 没有任何进程写
  `brightness`（2.0 的 sirius-powerd / sirius-gnome-blank 已删除）。

## 输入、产物

- 输入：`SIRIUS_BASE`、`SIRIUS_WORK`（工作目录）。统一入口 `./build.sh rootfs-{gnome,server}` 默认创建 `/tmp/sirius-rootfs.XXXXXX/`，成功后清理；加 `--no-tmp` 使用 `SIRIUS_WORK` 或默认的 `workspace/build/rootfs/` 并保留。日志在 `workspace/build/logs/`。直接调用子脚本时仍默认用 `workspace/build/rootfs/`。内核模块 + 固件不住 rootfs，住 system 分区仓库（`kernel/build-kernel-img.py` 打，见 docs/KERNEL-IMG-STORE.md），所以没有模块包输入。
- 产物（`*.tar.zst`/`*.simg`）不进库。
