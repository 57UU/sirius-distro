# 摄像头（Sony IMX363 / Qualcomm CAMSS）

后置主摄 Sony IMX363 的 mainline 适配记录（前摄 S5K3T1、副摄 S5K3E8/S5K5E8 暂无 mainline 驱动）。

## 1. 当前状态

| 项目 | 状态 | 说明 |
|---|---|---|
| 裸流采集（V4L2/CAMSS） | 已验证 | 后置 IMX363，4032×3024 RAW10 约 30.33 fps，支持息屏启动和采集中途息屏 |
| [离线硬件 ISP](#7-离线硬件-isp) | 实验性 | ICP/BPS 处理 RAW10，输出 P010，支持跨进程 DMA-BUF |
| libcamera / PipeWire 预览 | 部分可用 | 早期亮屏测试中 640×480、720p、1080p 均约 30 fps。本次回归只测 V4L2 裸流 |
| 方向 | 待确认 | DT 设为 `rotation = <270>`，需要在预览应用中确认 |
| 3A / 闪烁 | 未标定 | 未接入镜头马达和模组标定，室内灯光下可能闪烁 |
| GNOME Snapshot | 不稳定 | 历史测试有 GTK4 `gdk_subsurface_attach` 断言退出 |

## 2. 息屏后停流的原因与修复

原驱动在显示器关闭后启动采集会得到 0 帧。先亮屏出流、再关闭显示也能触发停流。早期记录中，连续采集 14.8–94.7 秒后或空闲一段时间后发生过同样的现象。复测时无需重启，点亮显示再重新开流即可出帧。判断显示状态要看 DRM DPMS，单独关闭背光可能仍保留显示资源。

安卓 `sdm670-camera.dtsi` 为三个 CSIPHY 各自声明了 `refgen`，并通过 CPAS 申请从 CAMNOC 到内存的带宽。Linux 之前只有 DSI 持有参考源，相机也依赖显示控制器在共享总线上的带宽请求。息屏时这两项资源一起被释放，即使 MCLK、CSIPHY、CSID、IFE 时钟仍然开启也会停流。

在 Sirius 服务器版上使用同一组 4032×3024 RAW10 参数，关屏后逐项测试。

| 相机持有 REFGEN | 相机申请内存带宽 | 观测结果 |
|---|---|---|
| 否 | 否 | 无帧 |
| 是 | 否 | VFE 帧中断恢复，仍无完整帧 |
| 否 | 是 | 无帧 |
| 是 | 是 | 连续 121 秒收到 3669 帧，序号连续，无 V4L2 错误标记 |

`sdm670.dtsi` 和 `camss.c` 需要配套更新。每个 CSI PHY 在上电时启用共享参考源，下电时释放。CAMSS 通过运行时电源管理，在恢复时为 HF0、HF1 两条到 DDR 的路径各申请 1 GB/s 峰值带宽，挂起时撤销请求。全幅 RAW10 有效载荷约 462 MB/s。1 GB/s 是实测有效的峰值请求，未测最低可用值。无需常亮显示或强制稳压器常开。

## 3. 设备树与原厂固件信息

### 设备树（`sdm710-xiaomi-sirius.dts`）

- **传感器**：`cci_i2c0` 下 `camera@10`（`sony,imx363`），4 lane，MCLK0（GPIO 13），`CAM_RESET0`（GPIO 30，低有效）。
- **供电**：`vana`（GPIO 8 → PM660L BOB 2.8V）、`vdig`（GPIO 29 → PM660 S6 ~1.224V）、`vif`（PM660 LDO14 1.8V）。
- **CAMSS / CSI**：`vdda-phy = L1A`、`vdda-pll = S6A`；CSI0 / CSID0 / VFE0 RDI0，4 lane，驱动声明的 link-freq 为 636 MHz。
- **方向**：`rotation = <270>;`、`orientation = <1>;`。当前驱动默认打开水平和垂直翻转，对应 SBGGR10 packed（`pBAA`）。关闭两项翻转时为 SRGGB10 packed（`pRAA`）。

### 原厂固件（`sirius_images_V12.5.1.0.QEBCNXM` `vendor.img`）

- 传感器配置全在 `vendor.img` 的 `/lib/camera/`（`system.img` 无相关配置）：`com.qti.sensormodule.imx363.bin`（131 KB，QTI `ParameterParser V1.1.0` 容器）与 `com.qti.tuned.ofilm_imx363.bin`（3.7 MB）。
- 容器内含多档分辨率寄存器序列（4032×3024、1920×1080、1280×720 等），但寄存器数组经编码拆分存储，还原原厂寄存器表需要额外解析。
- 参考厂商内核 `arch/arm64/boot/dts/qcom/` 下的 `sirius-sdm670-camera-sensor.dtsi` 和 `sdm670-camera.dtsi`。

## 4. 已修复问题

- **CAMSS 零缓冲启动导致用后卡死**：`drivers/media/platform/qcom/camss/camss-video.c` 原 `min_queued_buffers = 0`，libcamera 先 `STREAMON` 再 `QBUF` 时 VFE 无目标 buffer、不产生中断，导致死锁。改为 `q->min_queued_buffers = 1` 后，多轮启停（`libcamerasrc` / `pipewiresrc` / `v4l2-ctl`）恢复正常。
- **2016×1512 2×2 binning 模式**（`imx363.c`）：在 `supported_modes[]` 新增 2016×1512（`0x0900=1`, `0x034C=2016`, `0x034E=1512`），实测 30.29 fps 图像正常，降低后级 debayer 负载。

两种模式共用同一套 VT PLL。IMX363 现在按像素阵列时序向 V4L2 报告 840 MPixel/s。全幅模式每行 8832 个像素时钟，默认帧长 3136 行，换算得到 30.328 fps。此前按 MIPI 吞吐量上报 508.8 MPixel/s，应用会算出 18.37 fps。曝光上限从初始化起就等于当前帧长减 10 行，并随 VBLANK 变化。

SDM670 的 VFE 根据像素速率和位深选择时钟。原先 CSID 在上电时又把同一时钟设回最低档 100 MHz，像素速率修正后会导致开流报 `-EBUSY`。现在 CSID 只使能这路时钟，保留 VFE 选定的频率。IMX363 两种 RAW10 模式实测均为 320 MHz。

## 5. 其他已知限制

- **硬件 ISP（VFE PIX）未打通**：`msm_csid0` pad4 → `msm_vfe0_pix` → `/dev/video3` 尚缺格式对齐（`-EPIPE`），且主线缺 3A 统计与 libcamera Qualcomm ISP pipeline handler。
- **3A / 闪烁**：libcamera `IPASoft` 缺 `imx363` `CameraSensorHelper` 与 `imx363.yaml`，回退到 `uncalibrated.yaml`，需在用户态 libcamera 补充。
- **GNOME Snapshot 退出**：卡住时日志报 `gdk_subsurface_attach: assertion 'sibling != subsurface' failed`，属 GTK4 Wayland subsurface 问题。

## 6. 回归验证

先用 `media-ctl -p` 确认设备名和链接。下面的命令假定 IMX363 已连接到 CSIPHY0、CSID0、VFE0 RDI0，所有 pad 和采集节点的 Bayer 顺序及尺寸已对齐。节点号可能随内核版本变化。

```sh
media-ctl -p
v4l2-ctl -d /dev/v4l-subdev18 --get-ctrl pixel_rate,horizontal_blanking,vertical_blanking,exposure
v4l2-ctl -d /dev/video0 --stream-mmap=5 --stream-count=3700 --stream-to=/dev/null
```

分别测试息屏启动、亮屏采集中途息屏、停止采集后再次打开。采集时和关闭采集应用后，在另一终端检查资源。

```sh
cat /sys/class/drm/card*-DSI-1/dpms
sudo grep refgen /sys/kernel/debug/regulator/regulator_summary
sudo grep -E 'qxm_camnoc_hf[01]@|qxm_mdp[01]@|qns_mem_noc_hf@' /sys/kernel/debug/interconnect/interconnect_summary
sudo dmesg | grep -iE 'camss|imx363|vfe|csid|csiphy'
```

息屏出流时 REFGEN 应有相机引用，两个 CAMNOC HF 节点的峰值应为 `1000000` kB/s。停止采集且显示仍关闭时，引用数和峰值请求都应归零。不能仅凭 `/dev/video*` 存在判定出图正常。

## 7. 离线硬件 ISP

驱动位于 `kernel/linux-sirius/drivers/media/platform/qcom/sirius-icp/`，Sirius 默认配置启用 `CONFIG_VIDEO_QCOM_SIRIUS_ICP=m`。板级设备树 `sdm710-xiaomi-sirius.dts` 定义 ICP 的独立 SMMU 流、时钟和电源域。`./build.sh kernel` 将树内模块 `sirius_icp`、DTB、`glue/isp/` 和 `glue/scripts/sirius-isp` 放入同一个内核镜像。支持 glue 的系统可单独升级内核镜像。保留原厂 `vendor` 分区，真机测试所用版本为 MIUI V12.5.1.0.QEBCNXM。

在手机上执行。默认的 `status` 仅读取驱动状态，`verify` 使用合成图案，`dma-compare` 交替比较指针和 DMA-BUF 接口。这三个命令都不会开启相机。

[整机自检](TESTING.md)已包含离线 ISP。默认运行 `sirius-isp dma`，加 `--full` 时运行 `sirius-isp verify`。相机或 ISP 正忙时，工具返回 75，自检记为 SKIP。

```sh
cd /mnt/sysmod/glue/scripts
sudo ./sirius-isp status
sudo ./sirius-isp verify
sudo ./sirius-isp dma-compare
```

关闭其他相机程序后，可用下面的命令短时开启 IMX363。测试只输出统计数据，图像在手机内存中处理完即释放。

```sh
sudo /mnt/sysmod/glue/scripts/sirius-isp dma-full     # 4032×3024 全幅 1 帧
sudo /mnt/sysmod/glue/scripts/sirius-isp dma-binned   # 2016×1512 合并模式 4 帧
```

正常应看到 `phase=complete result=0`，`opened` 和 `closed` 相同，实拍的 `dma_frames` 应分别为 1 和 4。若驱动不可用，检查 `modinfo sirius_icp`、`/sys/bus/platform/devices/ac10000.icp/report` 和 `dmesg`。若固件缺失，检查 `systemctl status run-sirius-isp-vendor.automount run-sirius-isp-vendor.mount` 和 `/dev/disk/by-partlabel/vendor`。

### 固件加载

镜像只带 `/lib/firmware/qcom/sdm710/sirius/CAMERA_ICP.elf` 的软链接。访问时 systemd 把 vendor 以 `ro,noload,nodev,nosuid,noexec` 挂到 `/run/sirius/isp/vendor`，空闲 60 秒后尝试卸载。驱动用 Linux 固件接口读取 `firmware/CAMERA_ICP.elf`，由 A5 执行。构建和运行均无需 Android SDK 或 Bionic。开机无需启动相机或加载 A5 固件。可用 `modinfo -F intree sirius_icp` 检查树内模块标记，预期输出 `Y`。

### 数据路径和限制

- CAMSS 采集 BGGR RAW10，完成 DQBUF 后用 `VIDIOC_EXPBUF` 导出。采集进程保留这些缓冲区并停流，然后经 `AF_UNIX/SOCK_SEQPACKET` 和 `SCM_RIGHTS` 把文件描述符传给处理进程。
- 处理端从 `/dev/dma_heap/system` 分配输出，向 `/dev/sirius-bps` 提交同步 `SIRIUS_BPS_DMABUF`。BPS 直接从采集页读取并写入 P010 页。往返各有 24 字节消息正文及描述符，像素不经过 socket。帧处理期间调用方独占输入和输出，完成后才能重新入队或交给下游。CPU 访问共享页需配对调用 `DMA_BUF_IOCTL_SYNC`。
- [内核 UAPI](../kernel/linux-sirius/include/uapi/linux/sirius_bps.h) 和 [Python 示例](../glue/isp/fd_bps.py)给出了参数布局。全幅 RAW 行跨度可用 5040 或 5056，合并模式可用 2528 或 2560。P010 的 Y、UV 在同一 fd 中连续排列，行跨度均为宽度乘 2，小端 16 位字的高 10 位有效。DMA-BUF 长度需按页对齐。
- 硬件完成去马赛克、单位增益白平衡、全范围 BT.601 矩阵变换和色度下采样。每批重新建立固件会话。IPE 仅验证到会话和输入输出配置，尚未接入自动曝光、自动白平衡、自动对焦或原厂画质调校。系统相机应用和 libcamera 仍走原有预览路径。
