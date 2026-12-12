# Venus 视频编解码笔记（2026-10 初验，2026-12-12 更新）

sdm710 venus（`aa00000.video-codec`），固件 + 驱动 + 硬件三层已通。IPA/CDSP 见 `firmware/README.md`，本篇只记 venus。

## 1. 固件（`firmware/venus-sirius/`，已入库）

| 文件 | 说明 |
|---|---|
| `venus.mbn` | 由 modem 分区 `image/venus.mdt` 改名（内容相同，md5 `9ca486b4`，手机端实测一致） |
| `venus.b00-b04` | 同上 modem 分区原样 |
| `mba.mbn` | 沿用 `pyxis-phone` 包里的（238304B），venus 先于 video fw 加载成功，无需动 |

原理：驱动 `venus_load_fw` 调 `qcom_mdt_load(dev, mdt, fwname, ...)`，`fwname` 按 DT 的 `firmware-name`（`qcom/sdm710/pyxis/venus.mbn`）取头文件，再推导 `.bXX` 分段；上游 Debian 包 `.mdt`/`.mbn` 即同一文件两名，改名与上游一致。

目标路径 `/lib/firmware/qcom/sdm710/pyxis/venus.{mbn,b00-b04}`，由 `kernel/build-kernel-img.py` 的 `stage_firmware()` 布置。

## 2. 验证结论

- 解码：H.264 干净、`HEVC` 90 帧全出、`H.264 2560x1440` 实时解完。硬件实际支持 H.264 / VP8 / VP9 / HEVC / MPEG-2（以解码器节点的 `--list-formats-out` 为准；ffmpeg 编译期列表多出的 H.263/MPEG-1/MPEG-4/VC-1 设备不支持）。
- 编码（2026-10-23 复验）：H.264 经 `v4l2-ctl` 直调多次出有效流（640x480、1280x720），`ffprobe` + 软解回放通过；实录 720p60（481 帧）Venus 硬编画面正确（缩略图见测试记录）；高度会被驱动对齐到 32（720→736），见坑 4。
- 节点（7.2.3 #4 实测，以 `-D` 的 card 名和队列方向为准）：`/dev/video12` encoder（OUT 进 raw，CAP 出编码）、`/dev/video13` decoder（OUT 进编码，CAP 出 raw）；video0-11 是相机 ISP。旧版内核节点号可能相反，不要硬编码。
- `fw_level`（`/sys/kernel/debug/venus/fw_level`，需 root）可读即固件会话层正常。

## 3. 坑

1. **ffmpeg 打不开编码器先看 pix_fmt**：必须 `-pix_fmt nv12`，默认的 yuv420p 会在 open 直接 EINVAL（源码 `libavcodec/v4l2_m2m_enc.c` 的 `v4l2_encode_init()`：拿驱动 `S_FMT` 回来的 NV12 去比对 `avctx->pix_fmt`，yuv420p 对不上就拒）。
2. **旧版 FFmpeg 直接硬编曾出现段错误**。在 trixie FFmpeg 7.1.5 上用 NV12 输入也曾触发 `SIGSEGV`。可用 VA-API，或使用下文带对齐修复的独立 FFmpeg。
3. **旧内核的并发问题**。第二个会话启动时报 `session error: event id:100e (2002)`，后续可能出现 `DQBUF: Input/output error`。见下文的单核心调度修复。
4. **编码缓冲区高度按 32 行对齐**。例如 1280×720 会分配 736 行亮度平面。必须按分配高度找 UV 起点，同时只从输入图像读取可见行，再设置裁剪区域。下文的两条编码路径都能输出可见高度 720。
5. **时间戳一烂即静默 wedging（解码侧）**：ShadowPlay 1440p 文件（DTS 大量重复）直接硬解卡死（0 CPU、无报错、`poll` 等到天荒地老，只能 kill）；`ffmpeg -c copy` remux 后实时解完。喂包前先保证时间戳干净。
6. **装包**：trixie 源（含清华镜像）可直接 `apt install -y v4l-utils ffmpeg`（带 v4l2m2m）。旧的 WSL 搬 `.deb` / BtbN 静态包方式已过时（2026-10-23 起设备即用源里版本）。
7. **改名规则通用**：`ipa_fws`/`cdsp` 同为 modem 分区 `.mdt` → `.mbn` + 分段，见 firmware 表。

### V4L2 M2M 直接调用

旧内核向固件发送空地址的流结束标记时，HEVC 可能在最后一帧后一直等待，VP9 可能触发固件异常。
本仓库在 SDM670 系列的 HFI 4 路径分配一页 DMA 内存，给没有地址和负载的结束标记使用，
并以 `U32_MAX` 区分应用缓冲区。实现参考了 [Linux 媒体补丁讨论](https://lkml.iu.edu/2609.3/10653.html)
和 [SDM712 的测试记录](https://lkml.rescloud.iu.edu/2612.0/14871.html)。
Sirius 上依次解完 H.264、HEVC Main 和 VP9，连续四轮共 12 次，每次均输出 150 帧并正常结束。

Debian FFmpeg 7.1.6 直接调用 `hevc_v4l2m2m` 还缺少 Main10 的 P010 映射。
[Sirius 版 FFmpeg](../src/ffmpeg/README.md) 补齐了映射，修复了解码启动期间丢包和 NV12 编码的对齐、裁剪问题。
执行 `./build.sh ffmpeg` 可单独打包。它不随 system 镜像替换系统的 FFmpeg 或 libavcodec。
在手机上运行 `./scripts/test-venus-v4l2.sh /path/to/unpacked`，用 4 个输入缓冲区检查四种码流
从启动到最后一帧的输出，再检查 H.264 和 HEVC 编码的帧数与尺寸。

## 4. VA-API

system 镜像默认打包 [glue/vaapi](../glue/vaapi/README.md) 中的预编译驱动。
源码子模块 [57UU/venus-vaapi-driver](https://github.com/57UU/venus-vaapi-driver) 来自
[snowf14k3/venus-vaapi-driver](https://github.com/snowf14k3/venus-vaapi-driver)。
它把 libva 的调用转给 Venus V4L2 M2M 驱动，无需开放 `/dev/dma_heap`。
内核调度修复随 `venus-core.ko` 一起交付。

### 升级后使用

已有 glue 支持的 Debian 13 arm64 系统更新 system 镜像并重启即可。启动时 `systemd-tmpfiles`
将 `/usr/lib/aarch64-linux-gnu/dri/{msm,venus}_drv_video.so` 链接到
`/mnt/sysmod/glue/vaapi/venus_drv_video.so`。已有同名文件或软链接会保留。
libva 根据 MSM DRM 自动选择驱动，无需全局环境变量。
新构建的 GNOME 和 Server rootfs 默认安装 `libva2`、`libva-drm2` 和 `vainfo`。
只升级 system 会保留原有 rootfs，旧系统缺少这些包时可执行
`sudo apt install --no-install-recommends libva2 libva-drm2 vainfo`。

```bash
sudo /mnt/sysmod/glue/scripts/sirius-test --vaapi
vainfo --display drm --device /dev/dri/renderD128
```

如需实际测试编解码，可另装 Debian 的 FFmpeg。

```bash
sudo apt install --no-install-recommends ffmpeg
sudo /mnt/sysmod/glue/scripts/sirius-test --vaapi --full
ffmpeg -hwaccel vaapi -hwaccel_device /dev/dri/renderD128 \
  -hwaccel_output_format vaapi -i input.mp4 -benchmark -f null -
```

上面的 FFmpeg 命令把解码结果留在 VA 表面。要读回 CPU 内存，可在 `-f null` 前加 `-vf hwdownload,format=nv12`，
Main10 改用 `-vf hwdownload,format=p010le`。单进程设置 `VENUS_VAAPI_SYNC=1` 可保留 DMA-BUF 直写并逐帧等待，
设置 `VENUS_VAAPI_FORCE_COPY=1` 可强制使用 MMAP 拷贝，
设置 `VENUS_VAAPI_EXPERIMENTAL_HEVC_DECODE=0` 可关闭 HEVC 解码，保留 HEVC 编码。

设备端 [一键自检](TESTING.md) 默认包含 VA-API，`--vaapi` 可单独检查。自检会清除驱动选择相关的环境变量，以验证开机后的默认配置。
如果已有其他 MSM 驱动，可在使用应用时单次指定 `LIBVA_DRIVERS_PATH=/mnt/sysmod/glue/vaapi`。
已有镜像的回归测试可运行 `./scripts/test-vaapi.sh --concurrent /mnt/sysmod/glue/vaapi`。

### 重编与单独试用

仅更新内核镜像时无需编译 VA-API 驱动。重编驱动需要初始化源码子模块。
在 Debian 13 arm64 上原生构建，开发包需要 `build-essential meson ninja-build pkg-config libva-dev libdrm-dev`。
设备端测试需要 `vainfo`、含 libx265 的 `ffmpeg`。如有 `strace`，测试还会检查实际出队的缓冲区类型。
当前用户需要能够访问 DRM render 节点和 Venus 节点，默认用户已加入 `render` 和 `video` 组。

```bash
git submodule update --init src/venus-vaapi-driver
./build.sh vaapi
./scripts/test-vaapi.sh
```

在 Debian 的非 arm64 主机上交叉编译时，准备好 `dpkg-dev`、arm64 交叉工具链、目标平台的
`pkg-config`、`libva-dev:arm64` 和 `libdrm-dev:arm64`。自备 sysroot 时可用
`VAAPI_CROSS_FILE=/path/to/arm64.ini ./build.sh vaapi` 指定 Meson 交叉配置。
将整个 `build/vaapi/` 目录连同软链接复制到手机，执行 `./scripts/test-vaapi.sh /path/to/vaapi`。

`./build.sh vaapi` 会传入 `-Dsirius=true`，默认开启 HEVC Main 和 Main10 硬解。该命令只输出到
`build/vaapi/`，验收后按 [维护说明](../glue/vaapi/README.md) 更新随镜像交付的版本。
试用本地构建时只对目标进程设置搜索路径。

```bash
LIBVA_DRIVERS_PATH="$PWD/build/vaapi" vainfo --display drm --device /dev/dri/renderD128
```

### Sirius 实测

内核 `7.3.8-sdm670+`，libva 2.22.0，FFmpeg 7.1.6。测试使用普通用户和 DRM，无需桌面。

| 格式 | VA-API 解码 | VA-API 编码 |
| --- | --- | --- |
| H.264 8-bit | 通过，包含 B 帧样本 | 通过，含 854×480、1280×720 和 1920×1080 |
| VP8 | 通过 | 通过 |
| VP9 Profile 0 | 通过 | 无 |
| HEVC Main | NV12，1080p 通过 | 1280×720 通过 |
| HEVC Main10 | P010，1080p 通过 | 未开放 |

驱动先通过 sysfs 过滤相机设备，再用 `VIDIOC_QUERYCAP` 识别编码和解码节点。实机上二者的编号会在重启后交换。
编码器在两次 `S_FMT` 后用 `VIDIOC_S_SELECTION` 设置可见区域，在保留缓冲区对齐的同时让 720p 码流显示为 720 行。
直接使用 FFmpeg 的 `h264_v4l2m2m` 仍走独立的代码路径。

H.264 和 HEVC 在内核接受解码顺序输出后，直接将目标 VA 表面的 DMA-BUF 交给 CAPTURE 队列。
首帧完成格式协商后，最多同时提交 4 帧。出队时按槽位核对帧标签、文件描述符和缓冲区范围。
映射、导出、复用或转交编码器前等待对应帧完成，销毁解码上下文前排空队列。
应用可以保留已导出的 DMA-BUF 文件描述符。为避免应用读到写了一半的画面，这类表面再次用于解码时，
驱动会在 `vaEndPicture` 返回前等待写入完成。首次协商布局或导入失败时退回 MMAP。
VP8 和 VP9 仍使用独立缓冲池，兼容隐藏帧。压缩码流仍通过 OUTPUT 队列提交。
Main10 的 P010 格式要等到码流触发 `SOURCE_CHANGE` 后才能看到，初始格式列表只显示 NV12 和 Q08C。

`scripts/test-vaapi.sh` 用含 B 帧的 HEVC Main 和 Main10 样本对比 DMA-BUF 和 MMAP 两条路径的硬解与软解结果，
并检查 Main10 的 DRM PRIME 导出和三个分辨率的 H.264 编码。安装 `strace` 后还会检查异步和同步模式的
排队深度，实测峰值分别为 4 和 1，退出时均已排空。

### 并发转码与硬件忙

Sirius 的设备树根节点包含 `qcom,sdm670`，视频节点沿用 `qcom,sdm845-venus-v2`。
原驱动按两个视频核心分配负载。在已有会话时，新会话选到第二个核心会触发
`100e (2002)`，其中 `0x2002` 对应 `HFI_PROPERTY_CONFIG_VIDEOCORES_USAGE`。
即使两个会话都是 H.264 也能复现。倒换启动顺序时，后启动的解码器同样报错。

内核 `drivers/media/platform/qcom/venus/pm_helpers.c` 的修复让该平台的会话共享
`VIDC_CORE_ID_1`，继续按已有负载和可用频率判断是否允许新会话。实机上 H.264 和 HEVC Main
四种输入输出组合均可直接转码，720p30 各 45 帧。仅更换 VA-API 用户态驱动无法修复旧内核。

```bash
ffmpeg -hwaccel vaapi \
  -hwaccel_device /dev/dri/renderD128 -hwaccel_output_format vaapi \
  -i hevc-main.mp4 -c:v h264_vaapi -bf 0 -b:v 4M -an output.mp4
./scripts/test-vaapi.sh --concurrent /mnt/sysmod/glue/vaapi
```

资源竞争导致总负载超过可用频率时，`VIDIOC_STREAMON` 返回 `EBUSY`，libva 驱动将其映射为
`VA_STATUS_ERROR_HW_BUSY`（`0x22`）。FFmpeg 7.1.6 会打印 `34 (HW busy now)` 并结束本次任务。
`--concurrent` 测试在设备空闲时运行，使用两个声明为 720p240 的 H.264 编码会话触发竞争，
检查第一路完成、第二路收到忙状态以及释放后重试成功。测试限制了喂帧速度，240 是申请的帧率。

### 单路吞吐实测

同一台 Sirius，FFmpeg 7.1.6，每次取 150 帧样本的前 120 帧，三轮取中位数，单位为帧/秒。
解码用 `-benchmark -f null -`，VA-API 默认保留硬件表面，CPU 读回一行统一转换为 yuv420p。
旧版使用逐帧同步的 DMA-BUF 直写，新版使用多帧队列。V4L2 列在带结束标记修复的内核上实测。

| 任务 | 原 VA-API | 新 VA-API | V4L2 M2M |
| --- | ---: | ---: | ---: |
| H.264 720p 解码 | 70.05 | 108.30 | 106.19 |
| H.264 1080p 解码 | 30.47 | 56.60 | 55.25 |
| HEVC Main 1080p 解码 | 35.46 | 57.83 | 56.74 |
| HEVC Main10 1080p 解码 | 32.09 | 50.68 | 发行版 FFmpeg 无法输出 |
| H.264 1080p 解码并读回 CPU | 15.92 | 51.50 | 55.43 |
| H.264 1280×736 编码 | 67.00 | 67.57 | 71.26 |
| HEVC 1280×736 编码 | 64.62 | 66.48 | 73.98 |

另用打包的 Sirius 版 FFmpeg 完整解码 150 帧 Main10，单次 VA-API 为 50.11 fps，V4L2 为 51.21 fps。
这组测试未覆盖浏览器合成、显示和功耗。多帧排队主要提高吞吐，VA-API 解码每帧的 CPU 时间仍高于 V4L2。

编码使用内存中的 120 帧 NV12，目标 4 Mbps、GOP 30、无 B 帧，计入 VA 上传。复用 DMA-BUF 导入槽位后，
VA-API 的 H.264 和 HEVC 每帧 CPU 时间分别从 9.89 和 11.90 ms 降至 9.02 和 10.69 ms。
两条路径的实际码率有差异，编码数据仅用于比较吞吐。
