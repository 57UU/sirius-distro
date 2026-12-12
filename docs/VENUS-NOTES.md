# Venus 视频编解码 bringup 笔记（2026-10-16 初验，2026-10-23 复验+排障）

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
2. **ffmpeg v4l2m2m drain 段错误（未解）**：trixie ffmpeg 7.1.5、`-pix_fmt nv12`、lavfi 干净时间戳输入照样 `SIGSEGV`（`rc=139`）、输出 0 字节；旧记录里 master（N-127564）同样。查退出码不要接 `| head`（`$?` 会变成 head 的）。修需啃 ffmpeg 源码或等上游。
3. **失败会话会拖死 Venus，后续全 EIO**：特征是 `dmesg` 报 `session error: event id:100e (2002)` + `1004 (0)`，之后任何新会话（连 v4l2-ctl）`DQBUF: Input/output error`。恢复：残留 ffmpeg 进程还在就 `pkill -x -9 ffmpeg`（短名用 `-x` 安全，不会误杀 ssh）；段错误死掉的进程只能重启（`safe-reboot`）。
4. **高度 32 对齐**：720p 实际按 736 编（`S_FMT`/`G_FMT` 回 1280x736）。直接喂 720 行 raw 会逐帧错位、花绿屏。喂之前 `pad=1280:736:0:0`，或接受输出就是 736。
5. **时间戳一烂即静默 wedging（解码侧）**：ShadowPlay 1440p 文件（DTS 大量重复）直接硬解卡死（0 CPU、无报错、`poll` 等到天荒地老，只能 kill）；`ffmpeg -c copy` remux 后实时解完。喂包前先保证时间戳干净。
6. **装包**：trixie 源（含清华镜像）可直接 `apt install -y v4l-utils ffmpeg`（带 v4l2m2m）。旧的 WSL 搬 `.deb` / BtbN 静态包方式已过时（2026-10-23 起设备即用源里版本）。
7. **改名规则通用**：`ipa_fws`/`cdsp` 同为 modem 分区 `.mdt` → `.mbn` + 分段，见 firmware 表。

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
libva 根据 MSM DRM 自动选择驱动，无需全局环境变量。按需安装应用和 libva 运行库。

```bash
sudo apt install --no-install-recommends vainfo ffmpeg
sudo /mnt/sysmod/glue/scripts/sirius-test --vaapi --full
vainfo --display drm --device /dev/dri/renderD128
ffmpeg -hwaccel vaapi -hwaccel_device /dev/dri/renderD128 \
  -hwaccel_output_format vaapi -i input.mp4 -benchmark -f null -
```

上面的 FFmpeg 命令把解码结果留在 VA 表面。要读回 CPU 内存，可在 `-f null` 前加 `-vf hwdownload,format=nv12`，
Main10 改用 `-vf hwdownload,format=p010le`。单进程设置 `VENUS_VAAPI_FORCE_COPY=1` 可强制使用 MMAP 拷贝，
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
每次只排入当前目标，出队时核对帧标签、文件描述符和缓冲区范围。首次协商布局或导入失败时退回 MMAP。
VP8 和 VP9 仍使用独立缓冲池，兼容隐藏帧。压缩码流仍通过 OUTPUT 队列提交。
Main10 的 P010 格式要等到码流触发 `SOURCE_CHANGE` 后才能看到，初始格式列表只显示 NV12 和 Q08C。

`scripts/test-vaapi.sh` 用含 B 帧的 HEVC Main 和 Main10 样本对比 DMA-BUF 和 MMAP 两条路径的硬解与软解结果，
随后重新打开 H.264 编码器，对三个分辨率各测试 30 帧。HEVC 解码后独立启动硬编通过。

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

### 解码性能

在同一台 Sirius 上用同一份驱动对比默认路径和 `VENUS_VAAPI_FORCE_COPY=1`，使用上述 FFmpeg
`-benchmark -f null -` 命令。H.264 样本 150 帧，HEVC 样本 160 帧。内存为 FFmpeg 进程峰值 RSS，
不包含全部设备侧分配。结果不含 CPU 读回、显示或浏览器合成开销，功耗未测。

| 样本 | MMAP 拷贝 | DMA-BUF 直写 | 峰值 RSS 变化 |
| --- | ---: | ---: | ---: |
| H.264 720p | 40 fps | 71 fps | 113 → 86 MiB |
| H.264 1080p | 16 fps | 32 fps | 161 → 102 MiB |
| HEVC Main 1080p | 17 fps | 37 fps | 186 → 126 MiB |
| HEVC Main10 1080p | 11 fps | 33 fps | 246 → 126 MiB |
