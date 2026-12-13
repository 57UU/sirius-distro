# sirius-distro

小米 8 SE（sirius / sdm710）Linux 发行工程：把内核变成能用的系统。
内核源码在 [57UU/linux-sirius](https://github.com/57UU/linux-sirius)（分支 `feat/sirius-7.3`），

```text
boot/       U-Boot 启动镜像以及initrd源码
bionic/     ARM32 Android 运行库归档
firmware/   少量固件及原厂分区映射说明
rootfs/     rootfs 烘焙：overlay
src/        自研源码、第三方源码
orbital/    上游仪表盘
kernel/     内核区：system 镜像打包 + linux-sirius
glue/       内核/设备耦合 userspace 层：随内核镜像打进 system 分区，升级内核相关服务只刷 system
docs/       相关文档以及一些修复经验
```
制作过程：https://blog.57u.tech/2026/03/18/install-linux-on-android-device-mi8se/

# 刷机指南
从正式 Release 下载 `boot.img`、`kernel.tar.xz` 和 rootfs 镜像（`debian-xxx`）。

请保留兼容 MIUI V12.5.1.0 的原厂 `vendor`、`modem`、`dsp` 和本机 `persist` 分区。（简单来说就是 **要求底包是MIUI V12.5**，一般来说之前没有装过别的旧版原厂系统就没关系），
启动时需要从这些分区读取 GPU、音频、网络、相机固件及校准数据。详见[固件来源](firmware/README.md)。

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
| Bluetooth    | Working       | [doc](docs/BLUETOOTH.md) |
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

[`sirius-charge-limit`](docs/CHARGING.md#设置充电上限) 查看充电状态。长期插电时可用 `sudo sirius-charge-limit set 80` 设置 80% 停充、75% 恢复，USB 保持供电。运行 `sudo sirius-charge-limit off` 关闭限充。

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

Refer to [build doc](docs/BUILD.md).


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

This repository is a system integration and build orchestration project (mere aggregation).

- **Original content**: build scripts (`build.sh`, `rootfs/`, `kernel/build-kernel-img.py`), in-house tools (`src/`, `glue/scripts/`), systemd units, configs, and docs are under the [MIT License](LICENSE).
- **Third-party components**: submodules (`kernel/linux-sirius/`, `uboot/`, `boot/initrd/`, etc.), third-party sources, and prebuilt binaries in `boot/`, `glue/bin/`, `glue/lib/` keep their upstream licenses (GPL-2.0, GPL-2.0+, etc.).
- **Device firmware**: proprietary firmware belongs to its original owners; most is read-only from the phone's stock partitions, see the [firmware list](firmware/README.md).
