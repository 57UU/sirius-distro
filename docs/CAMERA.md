# 小米 8 SE 摄像头（Qualcomm CAMSS）

在 GNOME 相机中，通话和录像选 **Back Camera (IMX363)**，全分辨率拍照选 **Back Photo (IMX363)**。同一颗主摄分别实测 1080p 约 30 fps 和 4032×3024 约 9.6 fps。两种来源都支持本机 AK7374 连续自动对焦。切换到普通预览或关闭拍照来源后，BPS 会话随即释放。

| 想做什么 | 从哪里开始 |
|---|---|
| 区分六个来源，用主摄、副摄或前摄拍照 | [原厂调校拍照](#8-原厂调校拍照) |
| 测帧率、看 GPU 分段耗时、确认停流后 BPS 已关闭 | [Photo 性能与复测](CAMERA-PERFORMANCE.md) |
| 验证 RAW10、预览和连续对焦 | [回归验证](#6-回归验证) |
| 不打开摄像头，用合成图检查 BPS | [离线硬件 ISP](#7-离线硬件-isp) |
| 编译和打包 Sirius libcamera | [构建相机组件](#构建相机组件) |

## 1. 当前状态

下表记录传感器直接输出 RAW10 的速率。每张 `Photo` 需要三张连续 RAW，成片帧率见[整机测试结果](CAMERA-PERFORMANCE.md#取景帧率)。

| 摄像头 | 原生输出 | RAW10 排列 | 实测帧率 | 采集测试参数 |
|---|---|---|---:|---|
| 后置主摄 Sony IMX363 | 4032×3024 | BGGR | 30.33 fps | `raw-main` |
| 后置主摄 2×2 合并 | 2016×1512 | BGGR | 30.33 fps | `raw-main-binned` |
| 后置副摄 Samsung S5K5E8YX | 2592×1944 | GRBG | 29.89 fps | `raw-aux` |
| 前摄 Samsung S5K2T7SP | 5184×3880 | GRBG | 30.01 fps | `raw-front` |
| 前摄 2×2 合并 | 2592×1940 | GRBG | 30.02 fps | `raw-front-binned` |

服务器版实机已验证五档息屏采集和 RAW10 转 P010。主摄交给 BPS 时用双翻转得到 BGGR，libcamera 原始流在无翻转时为 RGGB。两颗三星传感器的排列用内置彩条确认，帧长加倍后分别实测 14.94 fps（副摄）、15.00 和 15.01 fps（前摄）。三路在 Debian libcamera 0.4 和 0.7.1 的软件 ISP 上均可输出 1280×720 ABGR8888。测试未覆盖多摄同步、双摄测深、预览方向或与 MIUI 的同场景画质对比。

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

`CONFIG_VIDEO_S5K_SIRIUS=m` 构建 [s5k-sirius.c](../kernel/linux-sirius/drivers/media/i2c/s5k-sirius.c)。驱动在探测时读取 `0x0000` 核对芯片 ID（副摄 `0x5e80`、前摄 `0x2147`），停流后关闭时钟并释放供电。CAMSS 要等三颗传感器都绑定后才能完成媒体图注册。开机探测前摄时如遇 CCI 读取芯片编号超时，驱动会短暂断电并重试一次。升级时应同时使用新 DTB 和模块。

### 原厂固件（`sirius_images_V12.5.1.0.QEBCNXM` `vendor.img`）

- 传感器配置全在 `vendor.img` 的 `/lib/camera/`（`system.img` 无相关配置）：`com.qti.sensormodule.imx363.bin`（131 KB，QTI `ParameterParser V1.1.0` 容器）与 `com.qti.tuned.ofilm_imx363.bin`（3.7 MB）。
- 副摄的初始化和开流序列来自 `com.qti.sensormodule.s5k5e8yx.bin`。前摄的两档时序和传感器补丁来自 `com.qti.sensormodule.s5k2t7sp.bin`。开流时，驱动通过 `/lib/firmware/qcom/sdm710/sirius/s5k2t7sp.bin` 软链接读取原厂容器中 380 个 16 位微码字，写入传感器易失 RAM。只支持上述 MIUI 容器布局，缺失或不兼容时前摄开流失败。
- 参考厂商内核 `arch/arm64/boot/dts/qcom/` 下的 `sirius-sdm670-camera-sensor.dtsi` 和 `sdm670-camera.dtsi`。

## 4. 已修复问题

- **CAMSS 零缓冲启动导致用后卡死**：`drivers/media/platform/qcom/camss/camss-video.c` 原 `min_queued_buffers = 0`，libcamera 先 `STREAMON` 再 `QBUF` 时 VFE 无目标 buffer、不产生中断，导致死锁。改为 `q->min_queued_buffers = 1` 后，多轮启停（`libcamerasrc` / `pipewiresrc` / `v4l2-ctl`）恢复正常。
- **主摄合并模式视野过窄**。先前的 2016×1512 模式只开启 `0x0900` 并减小输出尺寸，`0x0901` 仍为全幅的 `0x11`，实际只输出左上四分之一。现在按原厂合并模式设置 `0x0901=0x22`，将数字裁切窗口和输出尺寸同时设为 2016×1512，保留 4032×3024 阵列的完整视野。实测 60 帧 30.33 fps，未丢帧。16∶9 预览仍会裁掉 4∶3 画面的一部分高度。

两种模式共用同一套 VT PLL。IMX363 现在按像素阵列时序向 V4L2 报告 840 MPixel/s。全幅模式每行 8832 个像素时钟，默认帧长 3136 行，换算得到 30.328 fps。此前按 MIPI 吞吐量上报 508.8 MPixel/s，应用会算出 18.37 fps。曝光上限从初始化起就等于当前帧长减 10 行，并随 VBLANK 变化。

SDM670 的 VFE 根据像素速率和位深选择时钟。原先 CSID 在上电时又把同一时钟设回最低档 100 MHz，像素速率修正后会导致开流报 `-EBUSY`。现在 CSID 只使能这路时钟，保留 VFE 选定的频率。IMX363 两种 RAW10 模式实测均为 320 MHz。

## 5. 其他已知限制

- **硬件 ISP（VFE PIX）未打通**：`msm_csid0` pad4 → `msm_vfe0_pix` → `/dev/video3` 尚缺格式对齐（`-EPIPE`），且主线缺 3A 统计与 libcamera Qualcomm ISP pipeline handler。
- **实时预览**的曝光和白平衡仍由 libcamera 的软件 ISP 控制。Sirius IPA 已支持三颗传感器的模拟增益换算，控制延迟沿用上游默认值，尚未逐项测量。单次自动对焦和低光长曝光用于 Sirius 静态拍照管线。
- **GNOME Snapshot 退出**：卡住时日志报 `gdk_subsurface_attach: assertion 'sibling != subsurface' failed`，属 GTK4 Wayland subsurface 问题。

## 6. 回归验证

### 短时采集

检查主摄视野时，将手机固定并对准四角都有明显纹理的场景。比较 4032×3024 和 2016×1512 两档同方向的 RAW10，把前者宽高各缩小一半，四角和中心的构图均应一致。只检查帧率和输出字节数无法发现错误裁切。实机用绿色采样点做相关性对比，修复前与全幅左上角的相关系数为 0.95，修复后与整幅缩小图的相关系数为 0.98。系数随场景变化。

关掉其他相机客户端后执行。每个 `raw-*` 命令只开对应的一颗相机，检查 60 帧的序号、长度、时间戳和错误标志，不映射像素缓冲区。工具通过 libcamera 的 RAW 流采集。simple 管线将各自的 CSIPHY 路由到 CSID0 和 VFE0 RDI0，释放相机时恢复链路与格式。运行库随内核镜像提供，无需另外安装 `v4l-utils` 或 libcamera。

```sh
cd /mnt/sysmod/glue/scripts
./sirius-isp raw-front
./sirius-isp raw-front-binned
./sirius-isp raw-aux
./sirius-isp raw-main
./sirius-isp raw-main-binned
```

### libcamera 彩色预览流

**打开使用 libcamera 或 PipeWire 的应用即可自动应用预览调校。** 新版 GNOME 和 Server 默认包含 `libcamera-ipa` 和 `libspa-0.2-libcamera`。WirePlumber 按模组名区分两颗后摄。没有手动指定默认设备时，内置摄像头优先选择 IMX363。直接读取 V4L2 裸流的应用仍获得 RAW10。

开机时 `sirius-camera-ipa.service` 调用 ARM64 原生工具，根据只读 vendor 和系统 IPA 模板生成 `/run/sirius-glue/libcamera/ipa/simple/*.yaml`。随镜像提供的私有 0.7 模板另存于 `ipa-0.7/simple/`，供命令行工具兼容旧系统。生成配置不打开相机。两款 IMX363 在本版 MIUI 中的黑电平和 CCM 相同，预览使用共用参数，开机服务另将本机 EEPROM 中的光学校准字段暂存到内存，拍照时读取。systemd 用户会话通过 `/run/environment.d/70-sirius-camera.conf` 添加搜索路径，直接启动的客户端可通过 `/etc/libcamera/ipa/simple/` 下的软链接找到同一套配置。缺少调校文件或遇到未知模板时使用发行版配置。

| 已验证的版本 | 软件 ISP 使用的原厂参数 |
|---|---|
| Sirius 0.7.1，PipeWire 加载 libcamera 0.7 时默认使用 | 黑电平、原厂曝光表与亮度目标、白平衡参考点、随曝光和色温变化的 CCM |
| Debian trixie 0.4.0 | 各模组的黑电平，保留内置的 Awb、Lut 和 Agc |
| trixie-backports 0.7.1 | 黑电平和随色温变化的 CCM。该接口没有按曝光选择矩阵的输入，取原厂第二档环境光分支 |

WirePlumber 和 PipeWire 的 systemd 用户服务通过 `/run/systemd/user/` 中的配置优先加载 `/mnt/sysmod/glue/libcamera/lib`。只提供版本号为 0.7 的库，系统其他进程继续使用 Debian 库。Sirius IPA 仅对带 `sirius: 1` 的配置启用原厂参数。预览使用全帧颜色统计，静态拍照使用 16×16 分区测光。缺失原厂文件时仍可使用常规软件 ISP。

已装旧 rootfs 的设备需要更新到带此调校服务的内核镜像，并补齐用户态包。启用 trixie-backports 后，可用以下命令安装匹配版本。更新 PipeWire 会重启媒体服务，请先关闭音视频客户端。已有图形会话可在安装后重新登录。

```sh
sudo apt-get update
sudo apt-get --no-remove -t trixie-backports install libcamera-ipa libspa-0.2-libcamera libyaml-0-2 libegl1 libgles2 libvulkan1 pipewire pipewire-pulse
sudo systemctl restart sirius-camera-ipa.service
systemctl --user daemon-reload
systemctl --user restart pipewire pipewire-pulse wireplumber
wpctl status
```

用 `journalctl --user -b -u pipewire -u wireplumber | grep -E 'Using tuning file|Sirius factory'` 查看实际加载的文件和模组。旧 rootfs 的 SSH 会话若没有上述软链接，运行 `export LIBCAMERA_IPA_CONFIG_PATH=/run/sirius-glue/libcamera/ipa` 即可指定配置路径。

普通用户安装可选的匹配版本 `libcamera-tools` 后，可用下面的命令采集主摄预览流，查看 `SensorBlackLevels`、`ColourCorrectionMatrix` 和对焦状态。系统通过 udev 给所有本机账号开放相机节点和 `/dev/dma_heap/system`。

```sh
# 以下两行在单独的 shell 中启用与 PipeWire 相同的 Sirius 库
export LD_LIBRARY_PATH=/mnt/sysmod/glue/libcamera/lib
export LIBCAMERA_IPA_CONFIG_PATH=/run/sirius-glue/libcamera/ipa-0.7
cam -l
cam -c /base/soc@0/cci@ac4a000/i2c-bus@0/camera@10 -s role=viewfinder,width=1280,height=720 --capture=300 --metadata
```

空闲的 PipeWire 和 WirePlumber 会保留相机设备句柄。主摄马达随主摄开流上电，停流后关闭。`sirius-isp` 通过 CAMSS 电源状态和 libcamera 使用的媒体设备锁判断是否可采集。其他客户端正在使用相机时，采集命令返回 75，关闭预览后可再运行。需要三帧处理时选择 [`Photo` 来源](#8-原厂调校拍照)。需要主摄单次对焦时使用 [`tune-main`](#命令行拍照) 或直接请求 `StillCapture`。

### 主摄预览连续自动对焦

在 GNOME 相机中选择 **Back Camera (IMX363)** 或 **Back Photo (IMX363)**，将主体放在取景器中央。Sirius libcamera 会在普通主摄预览、录像和 `Photo` 连续取景时自动对焦。该功能仅适用于带 AK7374 的 `0x23` 主摄，依赖开机服务暂存的模组编号和驱动从 EEPROM 读取的有效行程。前摄、副摄、纯 RAW 及 RAW 混合流不启用。直接请求 `StillCapture` 和运行 `tune-*` 时保留单次对焦。当前没有点按选区和相位对焦。

[对焦算法](../src/libcamera/src/libcamera/pipeline/simple/sirius/autofocus.cpp)在已映射的 RAW10 缓冲区内取中央一半宽高的绿色采样点，估算经亮度归一化和噪声修正的清晰度。曝光稳定后先在校准行程内粗扫六个位置，再在峰值附近细调。合焦后，连续多帧偏离参考值才会局部寻焦，严重失焦时重新粗扫。短暂遮挡和缺少纹理时会抑制反复扫描。[马达控制](../src/libcamera/src/libcamera/pipeline/simple/sirius_af.cpp)分步调整镜头，忽略移动期间和稳定前的帧，停流后恢复原始位置。缺少校准或马达时仍可预览。

使用上面的 `cam` 命令检查 `AfState`（1 搜索、2 已合焦、3 未找到可靠焦点）和 `FocusFoM`（同一场景下的清晰度指标）。可在镜头前交替放置远近两张印刷品，再将手机固定，检查对焦状态和画面是否稳定。需要观察每次移动时在命令前加 `LIBCAMERA_LOG_LEVELS=SiriusAf:DEBUG`。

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

驱动位于 `kernel/linux-sirius/drivers/media/platform/qcom/sirius-icp/`，Sirius 默认配置启用 `CONFIG_VIDEO_QCOM_SIRIUS_ICP=m`。板级设备树 `sdm710-xiaomi-sirius.dts` 定义 ICP 的独立 SMMU 流、时钟和电源域。`./build.sh kernel` 将树内模块 `sirius_icp`、DTB、`glue/libcamera/` 和 `glue/scripts/sirius-isp` 放入同一个内核镜像。支持 glue 的系统可单独升级内核镜像。保留原厂 `vendor` 分区，真机测试所用版本为 MIUI V12.5.1.0.QEBCNXM。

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

- libcamera 使用 `FrameBufferAllocator` 分配 CAMSS 缓冲区，采集主摄 BGGR 或前摄、副摄 GRBG RAW10。请求完成后直接使用帧的 DMA-BUF 文件描述符。采集进程保留这些缓冲区并停流，然后经 `AF_UNIX/SOCK_SEQPACKET` 和 `SCM_RIGHTS` 把文件描述符传给处理进程。
- 处理端从 `/dev/dma_heap/system` 分配输出，向 `/dev/sirius-bps` 提交同步 `SIRIUS_BPS_DMABUF`。BPS 直接从采集页读取并写入 P010 页。往返各有 24 字节消息正文及描述符，像素不经过 socket。帧处理期间调用方独占输入和输出，完成后才能重新入队或交给下游。CPU 访问共享页需配对调用 `DMA_BUF_IOCTL_SYNC`。
- [内核 UAPI](../kernel/linux-sirius/include/uapi/linux/sirius_bps.h) 和 [C++ 接口](../src/libcamera/src/libcamera/pipeline/simple/sirius/dma.cpp)给出了参数布局。Bayer 顺序由上表中的尺寸决定。RAW10 的 DMA-BUF 行跨度为宽度乘 5/4 后向上对齐到 16 或 64 字节。实测前摄全幅为 6480 字节，前摄合并与副摄均为 3248 字节。P010 的 Y、UV 在同一 fd 中连续排列，行跨度均为宽度乘 2，小端 16 位字的高 10 位有效。DMA-BUF 长度需按页对齐。
- 上述 `dma-*` 命令保持单位白平衡和全范围 BT.601 矩阵，便于核对数据通路。每批重新建立固件会话。调校单拍使用 `SIRIUS_BPS_COLOR`，连续取景使用 `SIRIUS_BPS_STREAM_COLOR`。两者都可以逐帧传入颜色矩阵。

## 8. 原厂调校拍照

**三颗摄像头各有两种 PipeWire 来源。** 普通来源用于实时预览、视频和通话。选择含 `Photo` 的来源后，每一帧都经过三帧合并、镜头阴影校正、BPS 去马赛克和原厂 Gamma。只保存视频帧的应用会保存最近一张处理好的照片，按键时间与曝光时间可能不同。

| 传感器 | 实时预览 | 调校拍照 | 拍照尺寸 |
|---|---|---|---|
| 主摄 | Back Camera (IMX363) | Back Photo (IMX363) | 4032×3024 |
| 副摄 | Back Auxiliary Camera (S5K5E8YX) | Back Auxiliary Photo (S5K5E8YX) | 2592×1944 |
| 前摄 | Front Camera (S5K2T7SP) | Front Photo (S5K2T7SP) | 5184×3880 |

`Photo` 来源以全分辨率连续取景。主摄先出画面，在取景期间完成对焦。刚打开时或主体距离变化后，请等画面清晰再按快门。拍摄期间保留当前焦点，持续失焦时才重新调整。长曝光、重新测光和移动镜头都可能拉长帧间隔。需要流畅预览或录像时选择普通来源。

处理上一张照片时，采集端继续测光和跟踪焦点，保留最近一组完整的 RAW。每张输出只合并同一曝光和镜头位置下连续的三帧。曝光改变、镜头移动或帧序号不连续时会清空旧帧。每路使用八个采集缓冲区，成像和准备下一张各占最多三个，至少两个留给 CAMSS。

如果 `Photo` 等待成片时连续 1 秒收不到 RAW 帧，libcamera 会自动重启采集，丢弃中断前未合成的帧，继续处理当前请求。每个请求最多重试一次，原有的 4 秒等待期限不变。正常测光、对焦期间只要还有 RAW 帧返回，就不会触发重启。可用 `journalctl --user -b -u pipewire -g 'Sirius Photo: no RAW frames'` 查看恢复记录。

### GPU 和 BPS 的生命周期

- `Photo` 首次成像时创建 [Vulkan 计算管线](../src/libcamera/src/libcamera/pipeline/simple/sirius/gpu.cpp)，通过 DMA-BUF 与 CAMSS 和 BPS 交换图像。[RAW10 着色器](../src/libcamera/src/libcamera/pipeline/simple/sirius/raw.comp)做三帧合成、线性化、黑电平、镜头阴影和白平衡。[RGBA 着色器](../src/libcamera/src/libcamera/pipeline/simple/sirius/rgba.comp)处理 BPS 输出的 P010，执行 Gamma、色度下采样和方向补偿。两个计算阶段都等待 GPU 完成才转交缓冲区。无法使用 Adreno 或导入缓冲区时，本次流自动改用 CPU 分块处理。
- `SIRIUS_BPS_STREAM_COLOR` 在首帧创建 BPS 固件会话，同一打开文件和同一对系统堆 DMA-BUF 可逐帧更新颜色矩阵。每次请求仍是同步的，只在流内复用固件、硬件上下文和映射。其他打开文件提交作业会得到 `EBUSY`。切换或关闭来源、最后一个文件引用释放、系统挂起、处理错误时会话结束。无新请求约 1.5 秒也会自动释放，之后可按需重新启动。普通 `Camera` 预览不开 BPS。单次拍照和离线诊断仍按作业释放资源。
- 用 `/mnt/sysmod/glue/scripts/sirius-isp status` 查看状态。详见[检查会话与时钟](CAMERA-PERFORMANCE.md#检查会话与时钟)和[性能排查](CAMERA-PERFORMANCE.md#性能排查)。

### 应用接入和权限

应用需要能选择来源并接收全幅 RGBA。PipeWire 和 WirePlumber 的用户服务设置 `LIBCAMERA_SIRIUS_PHOTO_SOURCES=1`，使每颗相机额外注册一个以 `/photo` 结尾的来源。原有来源的优先级更高，默认仍选 IMX363。普通 libcamera 进程只枚举三颗实体相机。所有来源互斥。

**直接调用 libcamera 的应用**使用随镜像提供的 0.7 库，单流请求 `StreamRole::StillCapture` 即可触发一次拍照。每次请求返回一帧及曝光时间、增益、白平衡、色温、色彩矩阵和中间帧时间戳。已扫描焦点时另有 `AfState`。默认全幅 ABGR8888，另支持 ARGB8888、XBGR8888、XRGB8888、RGB888、BGR888 和双平面 P010。RGB 支持按比例居中裁切和缩小，P010 使用原生尺寸，主摄保留 BPS 所需的双翻转方向。RGB 输出已补偿该翻转。多流请求不走这条管线。

安装与 0.7 匹配的 `libcamera-tools` 后可用以下命令测试主摄。命令仅显示统计和元数据。未指定随镜像提供的库时，直接调用 Debian libcamera 的应用沿用发行版的处理流程。

```sh
LD_LIBRARY_PATH=/mnt/sysmod/glue/libcamera/lib \
  LIBCAMERA_IPA_CONFIG_PATH=/run/sirius-glue/libcamera/ipa-0.7 \
  cam -c /base/soc@0/cci@ac4a000/i2c-bus@0/camera@10 -s role=still --capture=1 --metadata
```

所有本机账号均可直接使用相机，无需加入 `video` 组或运行 sudo。这也允许后台进程直接打开相机。udev 将 CAMSS、CCI 相机子设备、系统 DMA 堆和 `/dev/sirius-bps` 设为 `0666`。普通用户可提交五档相机尺寸的 `SIRIUS_BPS_COLOR` 和 `SIRIUS_BPS_STREAM_COLOR` 请求，每次限一帧。原始 EEPROM 保持只读且仅 root 可访问。启动服务仅提取主摄模组编号、主摄和前摄白平衡及镜头阴影网格，写入 `/run/sirius-glue/libcamera/calibration/`。批处理、原始 DMA 诊断和 sysfs 调试仍需管理员权限。

要复测连续取景，请使用 [`/photo` 来源和分段计时命令](CAMERA-PERFORMANCE.md#分段计时与像素对比)。上面的 `role=still` 命令测试单次拍照。

### 命令行拍照

`tune-*` 使用相同的 `StillCapture` 管线，请求 P010 输出。
`sirius-isp` 从手机只读挂载的 MIUI V12.5.1.0.QEBCNXM `vendor` 读取调校文件。以下命令只解析配置或处理合成图，不开相机。

```sh
cd /mnt/sysmod/glue/scripts
./sirius-isp profiles
sudo ./sirius-isp verify-tuning
```

关闭相机应用后，选一条命令短时打开相应传感器。默认报告模组、校准来源、曝光、估算色温、白平衡、对焦和输出亮度。图像处理后释放。

```sh
./sirius-isp tune-main          # 4032×3024
./sirius-isp tune-main-binned   # 2016×1512
./sirius-isp tune-aux           # 2592×1944
./sirius-isp tune-front         # 5184×3880
./sirius-isp tune-front-binned  # 2592×1940
```

仅在明确加 `--p010` 并重定向标准输出时，命令才会输出一帧 P010。诊断信息走标准错误，行跨度为宽度乘 2，字节数为宽度乘高度乘 3。例子会在用户主目录保存一张主摄照片，转换 PNG 需要 FFmpeg。

```sh
cd "$HOME"
/mnt/sysmod/glue/scripts/sirius-isp tune-main --p010 > main.p010
ffmpeg -f rawvideo -pixel_format p010le -video_size 4032x3024 -i main.p010 \
  -vf scale=in_range=full:in_color_matrix=bt601 -frames:v 1 main.png
```

### 处理流程

1. [Chromatix 解析器](../src/libcamera/src/ipa/simple/sirius/chromatix.cpp)从 `lib/camera/com.qti.tuned.*.bin` 的默认 SDR、无闪光灯分支读取曝光表、16×16 测光权重、白平衡参考点、线性化、黑电平、17×13 四通道镜头阴影网格、CCM 和 Gamma。构建时无需厂商文件。主摄 EEPROM 编号 `0x20` 和 `0x23` 分别选择 `ofilm_imx363` 和 `ofilm_imx363_ii`，副摄和前摄分别选择 `ofilm_s5k5e8yx` 和 `sunny_s5k2t7sp`。
2. 启动服务通过只读 AT24 NVMEM 获取主摄和前摄的本机白平衡和镜头阴影响应，结合参考模组参数计算修正值。`calibration=mesh+wb` 表示两者都已使用，`mesh` 表示只使用网格，`profile` 表示仅使用模组通用参数。副摄尚未接入 OTP。EEPROM 均不写入。
3. [单次测光与对焦](../src/libcamera/src/libcamera/pipeline/simple/sirius_still.cpp)根据 RAW 采样调整曝光行数和模拟增益，较长快门优先取 10 ms 的整数倍。低光拍照根据原厂表可将前摄曝光延长至约 80 ms、主摄至约 60 ms。模拟增益饱和时可对暗部做有限提升，`lift` 表示附加的曲线增益。亮度统计 `luma` 是 RAW 测光值与目标，`mean_Y` 是输出亮度统计。白平衡从近中性区域拟合原厂参考点，色温是估算值。有效样本不足时回退到模组初值。
4. 本机 `0x23` 主摄使用 AK7374。V4L2 镜头控件范围来自 EEPROM 的远焦、近焦位置，实测为 323–754。单次拍照时在范围内取七个位置，每处用四帧绿色梯度做对比度测量。缺乏稳定纹理时回到远焦，输出 `infinity-fallback`。全幅和合并模式可能选到不同焦点，近景、运动和连续追焦仍需验证。`0x20` 的 BU64748 未适配。
5. 单次拍照的 [CPU 像素处理](../src/libcamera/src/libcamera/pipeline/simple/sirius/pixels.c)从三张连续 RAW10 中合并变化小的采样点，运动处保留中间帧。应用原厂线性化和黑电平、镜头阴影、白平衡后写入独立的 DMA-BUF。BPS 硬件完成去马赛克和颜色变换，驱动将原厂 RGB 矩阵与 BT.601 合并，在色度下采样前应用。CPU 再用原厂 Gamma 曲线处理 P010。此路径需要额外的 RAW 缓冲和 CPU 处理。
6. 采集结束后恢复相机控件、格式和链路。低光长快门可能增加运动模糊，对焦扫描也会增加拍摄延迟。当前实现复用原厂调校数据，测光、白平衡估算、三帧降噪和对焦由项目自行实现。硬件 IPE 尚未处理图像，未复现 MIUI 的专有降噪、锐化、HDR 或夜景算法。

### 构建相机组件

[57UU/libcamera](https://github.com/57UU/libcamera) 子模块以 v0.7.1 为基线。`src/ipa/simple/sirius/` 维护共享的 Chromatix 和测光算法，`src/libcamera/pipeline/simple/` 管理采集、路由、单次测光和对焦，其 `sirius/` 目录负责多帧处理和硬件 BPS。`src/apps/sirius-isp/` 提供命令行客户端与离线诊断。设备的 ISP 工具无需 Python 或 Android 运行库。ARM32 Bionic 作为独立组件保留。

Debian 13 ARM64 主机安装 `build-essential meson ninja-build pkg-config openssl python3-yaml python3-ply python3-jinja2`，以及目标架构开发包 `libudev-dev libyaml-dev libssl-dev libegl-dev libgles-dev`。在 Debian amd64 上交叉编译时启用 arm64 多架构，开发包加 `:arm64` 后缀，另需 `dpkg-dev crossbuild-essential-arm64`。其他主机可用 `LIBCAMERA_CROSS_FILE` 指定带 ARM64 sysroot 的 Meson 配置。构建 Photo 的 GPU 加速路径还需要主机 `glslang-tools` 和目标端开发包 `libvulkan-dev`（交叉编译时加 `:arm64`）。缺少任一依赖时只编译 CPU 路径。Vulkan 版运行时依赖 `libvulkan1` 和 Mesa Turnip。

```sh
./build.sh libcamera                  # 单独编译到 build/libcamera/
python3 -B scripts/test-camera-tuning.py  # 主机 C++20 编译器和合成数据，无需厂商文件
./build.sh kernel                     # 自动增量编译并将运行库、签名 IPA 和 CLI 打进 glue
```

沿用旧内核配置时，除三颗传感器和 ISP 外，需启用 `CONFIG_EEPROM_AT24=m`、`CONFIG_VIDEO_AK7375=m` 和 `CONFIG_NVMEM_LAYOUTS=y` 才能读取校准并使用镜头。
