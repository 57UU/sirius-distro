# 小米 8 SE 摄像头（Qualcomm CAMSS）

三颗摄像头均可通过 V4L2 采集 RAW10。需要在手机上快速试用时，见[采集命令](#6-回归验证)和[离线硬件 ISP](#7-离线硬件-isp)。实拍命令逐个开启摄像头，不保存画面。

## 1. 当前状态

| 摄像头 | 原生输出 | RAW10 排列 | 实测帧率 | 采集测试参数 |
|---|---|---|---:|---|
| 后置主摄 Sony IMX363 | 4032×3024 | BGGR | 30.33 fps | `raw-main` |
| 后置主摄 2×2 合并 | 2016×1512 | BGGR | 30.33 fps | `raw-main-binned` |
| 后置副摄 Samsung S5K5E8YX | 2592×1944 | GRBG | 29.89 fps | `raw-aux` |
| 前摄 Samsung S5K2T7SP | 5184×3880 | GRBG | 30.01 fps | `raw-front` |
| 前摄 2×2 合并 | 2592×1940 | GRBG | 30.02 fps | `raw-front-binned` |

服务器版实机已验证五档息屏采集和 RAW10 转 P010。主摄排列以默认双翻转为准。两颗三星传感器的排列用内置彩条确认，帧长加倍后分别实测 14.94 fps（副摄）、15.00 和 15.01 fps（前摄）。三路在 Debian libcamera 0.4 的软件 ISP 上均可输出 1280×720 ABGR8888。测试未覆盖多摄同步、双摄测深、预览方向和原厂画质调校。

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

| 模组 | CCI 总线与 7 位地址 | 24 MHz 时钟 | 低有效复位 | CSIPHY | 通道数 | 链路频率 | 方向 / 旋转 |
|---|---|---|---|---|---:|---|---|
| IMX363 | CCI0 / `0x10` | MCLK0 / GPIO13 | GPIO30 | 0 | 4 | 636 MHz | 后 / 270° |
| S5K5E8YX | CCI1 / `0x18` | MCLK3 / GPIO16 | GPIO23 | 1 | 2 | 418 MHz | 后 / 270° |
| S5K2T7SP | CCI1 / `0x2d` | MCLK2 / GPIO15 | GPIO9 | 2 | 4 | 全幅 840 MHz，合并 279 MHz | 前 / 90° |

三路共用 PM660 L14 的 1.8 V I/O 电源。后置主副摄共用 GPIO8 控制的 2.8 V 模拟电源与 GPIO29 控制的 1.35 V 数字电源。前摄由 PM660L GPIO3、GPIO4 分别控制 2.8 V、1.05 V 两路电源。副摄的厂商引脚组名为 `cam_sensor_mclk1_active`，实际配置 GPIO16，主线对应 `cam_mclk3_default`。

`CONFIG_VIDEO_S5K_SIRIUS=m` 构建 [s5k-sirius.c](../kernel/linux-sirius/drivers/media/i2c/s5k-sirius.c)。驱动在探测时读取 `0x0000` 核对芯片 ID（副摄 `0x5e80`、前摄 `0x2147`），停流后关闭时钟并释放供电。CAMSS 要等三颗传感器都绑定后才能完成媒体图注册，升级时应同时使用新 DTB 和模块。

### 原厂固件（`sirius_images_V12.5.1.0.QEBCNXM` `vendor.img`）

- 传感器配置全在 `vendor.img` 的 `/lib/camera/`（`system.img` 无相关配置）：`com.qti.sensormodule.imx363.bin`（131 KB，QTI `ParameterParser V1.1.0` 容器）与 `com.qti.tuned.ofilm_imx363.bin`（3.7 MB）。
- 副摄的初始化和开流序列来自 `com.qti.sensormodule.s5k5e8yx.bin`。前摄的两档时序和传感器补丁来自 `com.qti.sensormodule.s5k2t7sp.bin`。开流时，驱动通过 `/lib/firmware/qcom/sdm710/sirius/s5k2t7sp.bin` 软链接读取原厂容器中 380 个 16 位微码字，写入传感器易失 RAM。只支持上述 MIUI 容器布局，缺失或不兼容时前摄开流失败。
- 参考厂商内核 `arch/arm64/boot/dts/qcom/` 下的 `sirius-sdm670-camera-sensor.dtsi` 和 `sdm670-camera.dtsi`。

## 4. 已修复问题

- **CAMSS 零缓冲启动导致用后卡死**：`drivers/media/platform/qcom/camss/camss-video.c` 原 `min_queued_buffers = 0`，libcamera 先 `STREAMON` 再 `QBUF` 时 VFE 无目标 buffer、不产生中断，导致死锁。改为 `q->min_queued_buffers = 1` 后，多轮启停（`libcamerasrc` / `pipewiresrc` / `v4l2-ctl`）恢复正常。
- **2016×1512 2×2 binning 模式**（`imx363.c`）：在 `supported_modes[]` 新增 2016×1512（`0x0900=1`, `0x034C=2016`, `0x034E=1512`），实测 30.29 fps 图像正常，降低后级 debayer 负载。

两种模式共用同一套 VT PLL。IMX363 现在按像素阵列时序向 V4L2 报告 840 MPixel/s。全幅模式每行 8832 个像素时钟，默认帧长 3136 行，换算得到 30.328 fps。此前按 MIPI 吞吐量上报 508.8 MPixel/s，应用会算出 18.37 fps。曝光上限从初始化起就等于当前帧长减 10 行，并随 VBLANK 变化。

SDM670 的 VFE 根据像素速率和位深选择时钟。原先 CSID 在上电时又把同一时钟设回最低档 100 MHz，像素速率修正后会导致开流报 `-EBUSY`。现在 CSID 只使能这路时钟，保留 VFE 选定的频率。IMX363 两种 RAW10 模式实测均为 320 MHz。

## 5. 其他已知限制

- **硬件 ISP（VFE PIX）未打通**：`msm_csid0` pad4 → `msm_vfe0_pix` → `/dev/video3` 尚缺格式对齐（`-EPIPE`），且主线缺 3A 统计与 libcamera Qualcomm ISP pipeline handler。
- **3A / 闪烁**：实测 libcamera 0.4 的 `IPASoft` 缺三颗传感器的专用参数和增益换算，回退到 `uncalibrated.yaml`。自动曝光、白平衡、抗闪烁和主摄对焦仍需适配。
- **GNOME Snapshot 退出**：卡住时日志报 `gdk_subsurface_attach: assertion 'sibling != subsurface' failed`，属 GTK4 Wayland subsurface 问题。

## 6. 回归验证

### 短时采集

关掉其他相机客户端后执行。每个 `raw-*` 命令只开对应的一颗相机，检查 60 帧的序号、长度、时间戳和错误标志，不映射像素缓冲区。工具按名称查找传感器，经过各自的 CSIPHY 路由到 CSID0 和 VFE0 RDI0，退出后恢复链路与格式。无需安装 `v4l-utils` 或 libcamera。

```sh
cd /mnt/sysmod/glue/scripts
sudo ./sirius-isp raw-front
sudo ./sirius-isp raw-front-binned
sudo ./sirius-isp raw-aux
sudo ./sirius-isp raw-main
sudo ./sirius-isp raw-main-binned
```

### libcamera 彩色预览流

已安装 `libcamera-tools` 和 `libcamera-ipa` 时，普通用户可先运行 `cam -l`。按路径末尾的地址区分两颗后摄，以下命令按前摄路径选取，采集 60 帧预览流并打印统计。系统通过 udev 给 `video` 组开放 `/dev/dma_heap/system`，供软件 ISP 分配输出缓冲区。

```sh
cam -l
cam -c /base/soc@0/cci@ac4a000/i2c-bus@1/camera@2d -s role=viewfinder,width=1280,height=720 --capture=60
```

### 低层排查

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
sudo dmesg | grep -iE 'camss|imx363|s5k|vfe|csid|csiphy'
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

关闭其他相机程序后，可用下面的命令逐个开启相机并将 RAW10 交给 BPS。测试只输出统计数据，图像在手机内存中处理完即释放。

```sh
cd /mnt/sysmod/glue/scripts
sudo ./sirius-isp dma-full          # 主摄 4032×3024
sudo ./sirius-isp dma-binned        # 主摄 2016×1512
sudo ./sirius-isp dma-aux           # 副摄 2592×1944
sudo ./sirius-isp dma-front         # 前摄 5184×3880
sudo ./sirius-isp dma-front-binned  # 前摄 2592×1940
```

正常应看到 `phase=complete result=0`，`opened` 和 `closed` 相同，主摄合并模式应为 `dma_frames=4`，其余实拍模式应为 `dma_frames=1`。若驱动不可用，检查 `modinfo sirius_icp`、`/sys/bus/platform/devices/ac10000.icp/report` 和 `dmesg`。若固件缺失，检查 `findmnt /mnt/sirius-vendor` 和 `/dev/disk/by-partlabel/vendor`。

### 固件加载

ISP 固件由 `/lib/firmware/qcom/sdm710/sirius/CAMERA_ICP.elf` 软链接提供。initrd 将 vendor 以 `ro,noload,nodev,nosuid,noexec` 挂到 `/mnt/sirius-vendor`，供 GPU、音频、IPA 与 ISP 共用，运行期间保持挂载。驱动用 Linux 固件接口读取 `firmware/CAMERA_ICP.elf`，由 A5 执行。构建和运行均无需 Android SDK 或 Bionic。开机无需启动相机或加载 A5 固件。可用 `modinfo -F intree sirius_icp` 检查树内模块标记，预期输出 `Y`。

### 数据路径和限制

- CAMSS 采集主摄 BGGR 或前摄、副摄 GRBG RAW10，完成 DQBUF 后用 `VIDIOC_EXPBUF` 导出。采集进程保留这些缓冲区并停流，然后经 `AF_UNIX/SOCK_SEQPACKET` 和 `SCM_RIGHTS` 把文件描述符传给处理进程。
- 处理端从 `/dev/dma_heap/system` 分配输出，向 `/dev/sirius-bps` 提交同步 `SIRIUS_BPS_DMABUF`。BPS 直接从采集页读取并写入 P010 页。往返各有 24 字节消息正文及描述符，像素不经过 socket。帧处理期间调用方独占输入和输出，完成后才能重新入队或交给下游。CPU 访问共享页需配对调用 `DMA_BUF_IOCTL_SYNC`。
- [内核 UAPI](../kernel/linux-sirius/include/uapi/linux/sirius_bps.h) 和 [Python 示例](../glue/isp/fd_bps.py)给出了参数布局。Bayer 顺序由上表中的尺寸决定。RAW10 的 DMA-BUF 行跨度为宽度乘 5/4 后向上对齐到 16 或 64 字节。实测前摄全幅为 6480 字节，前摄合并与副摄均为 3248 字节。P010 的 Y、UV 在同一 fd 中连续排列，行跨度均为宽度乘 2，小端 16 位字的高 10 位有效。DMA-BUF 长度需按页对齐。
- 硬件完成去马赛克、单位增益白平衡、全范围 BT.601 矩阵变换和色度下采样。每批重新建立固件会话。IPE 仅验证到会话和输入输出配置，尚未接入自动曝光、自动白平衡、自动对焦或原厂画质调校。系统相机应用和 libcamera 仍走原有预览路径。
