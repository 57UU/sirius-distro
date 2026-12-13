# sirius-distro

小米 8 SE（sirius / sdm710）Linux 发行工程：把内核变成能用的系统。
内核源码在 [57UU/linux-sirius](https://github.com/57UU/linux-sirius)（分支 `feat/sirius-7.3`），

```text
boot/       U-Boot 启动镜像（uboot/sirius-build.sh 打包）以及initrd源码
firmware/   需随镜像分发的少量固件及原厂分区映射说明
rootfs/     rootfs 烘焙：overlay（开机会拷进 / 的文件）+ 构建脚本
src/        自研源码、第三方源码获取说明
orbital/    上游仪表盘（获取说明，用于server系统的简易管理GUI）
kernel/     内核区：build-kernel-img.py（system 镜像打包）+ linux-sirius/（上游内核submodule，57UU/linux-sirius feat/sirius-7.3，需git submodule update --init）
glue/       内核/设备耦合 userspace 层（unit/脚本/设备守护二进制/私有运行库/Sensor Core 配置/自检脚本/udev/模块加载/ALSA UCM/运行期配置/manifest）：随内核镜像打进 system 分区，升级内核相关服务只刷 system
docs/       相关文档以及一些修复经验
```
制作过程：https://blog.57u.tech/2026/03/18/install-linux-on-android-device-mi8se/

# 刷机指南
从正式 Release 下载 `boot.img`、`kernel.tar.xz` 和 rootfs 镜像（`debian-xxx`）。
**请保留兼容 MIUI V12.5.1.0 的原厂 `vendor`、`modem`、`dsp` 和本机 `persist` 分区。** 启动时需要从这些分区读取 GPU、音频、网络、相机固件及校准数据。详见[固件来源](firmware/README.md)。

解锁 bootloader 并进入 Fastboot 模式。

## step1: 刷写 U-Boot（boot 分区）
```bash
fastboot erase dtbo
fastboot flash boot boot.img
```
需要清空dtbo，bootloader才会加载boot中的设备树

## step2：刷写 system（内核镜像）

system 分区包含内核模块、设备固件和设备耦合层。先解包，再刷入 `.img`。

```bash
tar -xf kernel.tar.xz
fastboot flash system kernel.img
```

## step3：刷写 rootfs.img
解压出simg文件

```bash
fastboot flash userdata xxxxx.simg
fastboot reboot
```
刷写 userdata 可能出现卡住的情况，这是正常的，eMMC没办法。

刷完后，使用fastboot reboot重启，可能会有假死的状态，请耐心等待，避免eMMC还没完成写入。

default password is 1234.

## Update

设备层（system分区）已与 rootfs（userdata分区） 解耦。因此升级时只需重刷 system 分区。

为了进一步简化升级流程，我们提供了升级脚本，脚本会查询 GitHub 的最新正式 Release：


```sh
sudo /mnt/sysmod/glue/scripts/sirius-kernel-update.py
```

默认直接从 GitHub 下载。加上 `-p` 后，脚本直连 GitHub API 查询版本，通过 `gh-proxy.org` 下载升级包。

离线升级时，用 `-f` 指定本地文件，支持tar归档与img格式。

```sh
sudo /mnt/sysmod/glue/scripts/sirius-kernel-update.py -f ./kernel-3.1.tar.xz
# sudo /mnt/sysmod/glue/scripts/sirius-kernel-update.py -f ./kernel-3.1.img
```

旧系统首次升级时，下载升级脚本并运行 `sudo python3 sirius-kernel-update.py `。 [升级脚本](glue/scripts/sirius-kernel-update.py)

# status

| Components   | Status        | Note |
| ------------ | ------------- | ---- |
| CPU          | Working       |      |
| GPU          | Working       |      |
| eMMC         | Working       |      |
| USB/USB-C    | Working       | PD 9V/2A |
| Thermal      | Working       |      |
| Touchscreen  | Working       |      |
| Battery      | Working       |      |
| LED          | Working       | notification, rear flash, front fill |
| Speaker      | Working       |      |
| Earpiece     | Working       |      |
| Headphone    | Working       | Type-C passive analog |
| Haptics      | Working       |      |
| Microphone   | Working       | bottom + top |
| Bluetooth    | Working       |      |
| WiFi         | Working*      | 5GHz high latency with MFP on|
| Modem/IPA    | Working       | single SIM only |
| GPS/GNSS     | Working       | outdoor verified |
| IR TX        | Working       |      |
| Camera       | Working       | [doc](docs/CAMERA.md) |
| Fingerprint  | Broken        |      |
| Video decode | Working       | H.264 VP8 VP9 HEVC MPEG-2 |
| Video encode | Working      | For unaligned V4L2 input see [note](docs/FFMPEG-V4L2-M2M.md)|
| VA-API       | Working  | |
| Sleep        | Partial       | s2idle works; deep/S3 unsupported |

## Sensors

| Sensor        | Status  |
| ------------- | ------- |
| Accelerometer | Working |
| Gyroscope     | Working |
| Magnetometer  | Working |
| Compass       | Working |
| Ambient Light | Working |
| Proximity     | Working |

## Boot

Uboot with UEFI support.


# 自制服务与工具

## 服务脚本（`/mnt/sysmod/glue/scripts`）

[相机应用](docs/CAMERA.md#8-原厂调校拍照)默认使用主摄实时预览。在 PipeWire 应用中选择 `Back Photo (IMX363)` 等带 `Photo` 的来源，可启用全分辨率三帧处理和硬件 ISP。切回普通预览后 BPS 会话随即释放。所有本机账号均可直接使用内置相机。帧率、分段耗时和检查步骤见 [Photo 性能与复测](docs/CAMERA-PERFORMANCE.md)。

[`sudo /mnt/sysmod/glue/scripts/sirius-test`](docs/TESTING.md) 用合成图检查 ISP 和跨进程 DMA-BUF 传递，加 `--full` 可覆盖六种分辨率和批处理。实拍测试和原厂 `vendor` 分区要求见[摄像头说明](docs/CAMERA.md#7-离线硬件-isp)。

```bash
sudo sirius-otg status|watch            # 只读诊断：角色归属、power/data role、boost、usb0（角色本身由内核自动管）
sudo sirius-wifi-auto on|off|status     # 默认 on（开机即看门狗，timer 每 5 分钟一轮）：开/关/看状态
sudo sirius-zram start|stop|status      # 默认 on（开机即有 swap）：lz4，50% 内存
sudo sirius-screen off|on|toggle|status # 默认亮屏（只动背光，不碰 SoC/WiFi/BT/SSH）
sudo sirius-wifi-add SSID [PASSWORD]    # 一次性：无头加 WiFi 配置
sudo safe-reboot                        # 一次性：sysrq 安全重启（sync→remount-ro→reboot）
```

## 二进制工具（`/mnt/sysmod/glue/bin`）

```bash
sudo sirius-remodeset                   # 手动救援：无头启动显示卡住时跑一次（DSI modeset 解卡）
```

开机自启、无需手动、默认全开。

# Extra Content

if you want to change splash screen, refer to boot-logo/ folder.

infrared / haptics: see `docs/HAPTICS-IR.md`.

charging / battery profile / SMB1355: see `docs/CHARGING.md`.

# 构建

```bash
./build.sh initrd        # initramfs  -> workspace/build/initrd.cpio.gz
./build.sh boot          # U-Boot     -> build/boot.img
./build.sh kernel        # 生成 build/kernel-<版本>.img 和 build/kernel-<版本>.tar.xz
./build.sh libcamera     # 单独编译 ARM64 相机组件到 build/libcamera/
./build.sh vaapi         # 可选重编 Venus 用户态驱动 -> build/vaapi/，更新预编译件见 glue/vaapi/README.md
./build.sh ffmpeg        # 可选的独立 FFmpeg 和 ffprobe，源码包与依赖见 src/ffmpeg/README.md
./build.sh rootfs-gnome  # GNOME rootfs -> build/debian-trixie-sirius-gnome-<日期时间>.simg
./build.sh rootfs-server # server rootfs -> build/debian-trixie-sirius-server-<日期时间>.simg
./build.sh rootfs-gnome --no-tmp # 改用 workspace/build/rootfs/，保留工作树
./build.sh all           # initrd -> boot -> kernel -> 两个 rootfs
./build.sh clean         # 清理 workspace/build/ 下的中间产物
```

`kernel` 目标需要 `patchelf`、GNU `tar` 和 `xz`，并须通过 `sudo ./build.sh kernel` 或免密 sudo 取得 root 权限。镜像里的 glue 必须是 root 所有。内核构建会编译 `src/libcamera` 子模块并打包相机运行库，依赖与交叉编译配置见[相机组件构建](docs/CAMERA.md#构建相机组件)。
system 镜像包含 Venus VA-API 驱动。新构建的 GNOME 和 Server rootfs 默认安装 `libva2`、`libva-drm2` 和 `vainfo`，可直接运行
`vainfo --display drm --device /dev/dri/renderD128`，详见 [VA-API](docs/VENUS-NOTES.md#4-va-api)。
设备守护进程依赖 rootfs 的 glibc（≥2.38）和 GLib 家族。VA-API 插件使用 Debian 的 libva、libdrm 和 C++ 运行库，见
[docs/KERNEL-IMG-STORE.md](docs/KERNEL-IMG-STORE.md) §4。

- 最终产物在 `build/`。
- 日志在 `workspace/build/logs/`
- base、initrd、U-Boot 在 `workspace/build/`

`/tmp` 是 tmpfs 时可减少包安装的同步写盘等待；GNOME 构建和打包同时占用约 8–10 GiB，

`./build.sh kernel` 在 `kernel/linux-sirius/` 增量构建 Image、Sirius DTB 和模块，再生成 system 分区镜像及发布归档。首次构建没有 `.config` 时使用 `sdm710-xiaomi-sirius_defconfig`。沿用旧配置时，请启用 `CONFIG_VIDEO_IMX363=m`、`CONFIG_VIDEO_S5K_SIRIUS=m` 和 `CONFIG_VIDEO_QCOM_SIRIUS_ICP=m`。CAMSS 需要等三颗传感器都绑定后才能完成媒体图注册。构建不依赖手机、Android SDK 或原厂 vendor 镜像。


# Acknowledgements
Thanks many opensource projects:

- kernel for sdm710: https://gitlab.com/sdm670-mainline/linux
- initrd: https://gitlab.com/sdm845-mainline/initrd
- orbital(lite panel): https://github.com/AthBe1337/Orbital
- Venus VA-API driver: https://github.com/snowf14k3/venus-vaapi-driver
- firmware & config: https://wiki.nura.eco/wiki/Xiaomi_Mi_9_Lite_(xiaomi-pyxis)
- uboot: https://gitlab.postmarketos.org/ellyq/u-boot
- android reference: https://github.com/Rocky7842/android_kernel_xiaomi_sdm710
- idea for libcamera: https://github.com/MT6895-Mainline/libcamera

## Other upstream dependencies

remote proc tools: https://github.com/andersson (pd-mapper, tqftpserv, rmtfs, qrtr)
base system: Debian trixie (rootfs builds; device firmware ships in the system-partition store)
qca-swiss-army-knife
initrd userspace: busybox

# License

本仓库本身是一个系统集成与构建编排工程（mere aggregation）。

- **本仓库原创内容（MIT License）**：  
  仓库中原创的构建脚本（`build.sh`、`rootfs/`、`kernel/build-kernel-img.py`）、自研工具与脚本（`src/`、`glue/scripts/`）、systemd units、配置文件及文档（`docs/`、`README.md`）均采用 [MIT License](LICENSE) 开源。本仓库仅对各组件进行镜像打包与编排，不与 GPL 组件构成代码级派生关系，因此本仓库原创部分按 MIT 独立授权。
- **子模块与第三方开源组件（遵循各自原许可证）**：  
  - Linux 子模块中的 `drivers/media/platform/qcom/sirius-icp/` 和 `src/libcamera/` 子模块按各文件中的许可声明使用。驱动保留 Qualcomm 下游 HFI 头文件的原许可声明。
  - `kernel/linux-sirius/`（GPL-2.0）、`uboot/`（GPL-2.0+）、`orbital/orbital-src/`、`boot/initrd/` 等子项目及第三方源码均保留并遵循其原有的开源许可证。
  - `boot/` 与 `glue/bin/`、`glue/lib/` 中包含的第三方预编译二进制/运行库（以及 Release 镜像中的 Debian rootfs 软件包）各自受其上游许可证（如 GPL/LGPL/BSD 等）约束；对应源码可通过本仓库 submodules 或上文 Acknowledgements 中的上游仓库获取。
- **设备固件（`firmware/`）**：  
  设备专有固件归原版权方所有。多数固件由手机原厂分区只读提供，保留在镜像中的文件及原因见[固件清单](firmware/README.md)。
