# Sirius 相机 Photo 性能与复测

主摄全幅 `Back Photo (IMX363)` 在这台小米 8 SE 上实测 **9.57 fps**，普通 `Back Camera (IMX363)` 的 1080p 预览为 **30.33 fps**。两种来源都支持主摄连续对焦。只有 `Photo` 在连续取景时复用 BPS 会话，切回普通来源即释放。六个来源的用途和单拍命令见[相机使用说明](CAMERA.md#8-原厂调校拍照)。

## 取景帧率

2026-12-13，Debian 13 ARM64、GNOME Wayland、Sirius libcamera 0.7.1、PipeWire 1.6.9、Mesa Turnip 26.1.6。使用 MIUI V12.5.1.0.QEBCNXM 的只读 vendor 固件。主摄为带 AK7374 的 `0x23` 模组。安装镜像并重启后，按下表顺序逐路采集，GStreamer 接收 RGBA 后立即丢弃。

| PipeWire 来源 | 输出尺寸 | 收到帧数 | 首帧 | 后续平均间隔 | 平均帧率 |
|---|---:|---:|---:|---:|---:|
| Back Photo (IMX363) | 4032×3024 | 144 | 1.17 s | 104 ms | 9.57 fps |
| Back Auxiliary Photo (S5K5E8YX) | 2592×1944 | 32 | 0.96 s | 101 ms | 9.86 fps |
| Front Photo (S5K2T7SP) | 5184×3880 | 24 | 1.90 s | 244 ms | 4.10 fps |
| Back Camera (IMX363) | 1920×1080 | 120 | 0.39 s | 33 ms | 30.33 fps |
| 切回 Back Photo (IMX363) | 4032×3024 | 32 | 1.20 s | 124 ms | 8.04 fps |

首帧时间从启动采集进程算到收到第一帧。其余帧率按 `(帧数 - 1) / (末帧到达时间 - 首帧到达时间)` 计算，包含首次出图后的对焦和曝光调整。两次主摄 Photo 的帧间隔中位数均为 99 ms，最长分别为 263 ms 和 265 ms，短测更容易受启动阶段影响。这些结果不含 GNOME 窗口绘制和 JPEG 编码，也未测长时间运行时的温度和整机功耗。

### 为什么主摄接近 10 fps

[采集管线](../src/libcamera/src/libcamera/pipeline/simple/sirius_still.cpp)每次消耗三张连续 RAW，成像期间同时准备下一组。若曝光改变、镜头移动或序号中断，就丢弃不兼容的旧帧。主摄原始流约 30.33 fps，稳定时每三帧合成一帧，理论上限约为 **10.11 fps**。另一次前摄暗光测试记录到约 80 ms 的曝光时间，光是收齐三帧就需约 240 ms。

### 主摄分段耗时

下表来自 `cam` 直接读取 4032×3024 的 `/photo` 来源。旧版使用 CPU 分块处理，每帧重建 BPS 会话，两轮各 42 帧，分别去掉前 8 帧。新版使用 Vulkan 和流内 BPS 会话，采集 100 帧，分段均值去掉第一帧。两组采用不同版本的取帧调度，数据用来定位瓶颈。

| 阶段 | 旧版均值 | 新版均值 | 新版日志字段 |
|---|---:|---:|---|
| 三帧降噪、线性化、黑电平、镜头阴影和白平衡 | 78.5 ms | 22.5 ms | `raw_us` |
| BPS 同步调用，含去马赛克和颜色矩阵 | 78.8 ms | 33.3 ms | `bps_us` |
| 原厂 Gamma、色度处理、RGBA 输出和方向补偿 | 82.5 ms | 23.5 ms | `rgba_us` |
| 应用侧平均出帧间隔 | 291 ms | 105 ms | 按相邻帧到达时间计算 |

新版首帧的 BPS 调用约 65 ms，包含固件加载、上电和会话配置。后续沿用该会话和同一对 DMA-BUF，每帧仍可更新颜色矩阵。三个计时字段的单位是微秒，包含提交和等待完成的时间。它们相加约 79 ms，应用侧还要等到可用的三帧、处理缓冲区和交付结果。后台测光和对焦与成像有重叠，不能把各自的耗时再全部加到帧间隔上。

## 复测 PipeWire

使用手机上运行桌面会话的普通账号，先关闭其他相机客户端。需要 `gstreamer1.0-tools`、`gstreamer1.0-pipewire` 和 `python3`。以下命令会打开主摄，只在内存中处理画面。可用 `wpctl status` 找到来源编号，再用 `wpctl inspect 编号` 查看实际的 `node.name`。采集时将 GStreamer 日志设为英文，方便脚本识别每帧的到达记录。

```sh
node=libcamera_input._base_soc_0_cci_ac4a000_i2c-bus_0_camera_10_photo
LC_ALL=C python3 -X utf8 - "$node" 4032 3024 144 <<'PY'
import statistics
import subprocess
import sys
import time

node, width, height, count = sys.argv[1:]
cmd = [
    "stdbuf", "-oL", "gst-launch-1.0", "-v", "pipewiresrc",
    f"target-object={node}", f"num-buffers={count}", "!",
    f"video/x-raw,format=RGBA,width={width},height={height}",
    "!", "identity", "silent=false", "!", "fakesink", "sync=false",
]
start = time.monotonic()
with subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True) as proc:
    stamps = [time.monotonic() for line in proc.stdout if "last-message = chain" in line]
    status = proc.wait()
    if status:
        sys.exit(f"gst-launch-1.0 退出码 {status}，请查看上方报错")
    if len(stamps) != int(count) or len(stamps) < 2:
        sys.exit(f"收到 {len(stamps)} 帧，预期 {count} 帧，请检查来源和格式")
gaps = [b - a for a, b in zip(stamps, stamps[1:])]
print(f"帧数 {len(stamps)}，首帧 {stamps[0] - start:.3f} s，平均 {1/statistics.mean(gaps):.2f} fps")
print(f"帧间隔均值 {statistics.mean(gaps)*1000:.1f} ms，中位数 {statistics.median(gaps)*1000:.1f} ms")
PY
```

换相机时一起修改 `node`、宽、高和帧数。普通主摄的节点名去掉末尾的 `_photo`，可用 `1920 1080 120` 复测。比较不同版本时尽量保持机位、照明和曝光一致。首帧出现时主摄可能仍在搜索焦点。

## Photo 停帧恢复

主摄全幅取景曾停在最后一张照片。跟踪记录中，CAMSS 完成了 1092 帧 RAW 后停止返回缓冲区。最后一帧完成时驱动仍持有 3 个缓冲区，随后 8 个缓冲区全部归还驱动，采集仍未恢复。此时 BPS 因空闲而关闭，单看 `stream=0` 无法判断停帧原因。

在同一台手机上，用独立的 libcamera 客户端对自己打开的采集节点调用 `VIDIOC_STREAMOFF`，模拟 RAW 中断。客户端保持原来的请求队列，只检查成片状态、字节数和时间戳。旧版在第 8 张后中断，下一张等待 4 秒后报错。安装修复版并重启后，在第 8、18、28 张之后各中断一次，下一张分别在 1.76、1.51、1.56 秒后到达，38 个请求全部成功。这项测试验证自动恢复，底层中断的原因仍待定位。

正常取景可将上方脚本的帧数改为 780。一次主摄全幅复测耗时 96.32 秒，首帧后最长帧间隔 282 ms，未触发恢复。排查间歇停帧时，用 `journalctl --user -b -u pipewire -g 'Sirius Photo: no RAW frames|Photo did not receive'` 区分采集重启和请求超时。

## 检查会话与时钟

在第二个终端分别于开流前、Photo 连续出图期间、切回普通相机后和退出应用后执行。读取状态不会打开相机。

```sh
/mnt/sysmod/glue/scripts/sirius-isp status
sudo grep -E 'cam_cc_(icp|bps)_clk ' /sys/kernel/debug/clk/clk_summary
```

| 观察时机 | 驱动报告 | ICP 和 BPS 时钟 |
|---|---|---|
| 刚开机，尚未执行 BPS 作业 | `phase=idle stream=0`，打开和关闭次数均为 0 | 关闭 |
| Photo 首帧处理完成，连续取景中 | `phase=stream stream=1 opened=1 closed=0 config=1`，`frames` 持续增加 | 开启 |
| 正常停流、切换回普通预览或应用退出 | `phase=complete result=0 stream=0`，`opened` 等于 `closed` | 关闭 |

看时钟名后的使能和准备计数，空闲时两者都应为 0。频率栏可以保留非零值。普通预览不会启动 BPS，状态文件会保留上一批作业的计数。实测主摄客户端收到 144 帧时，驱动处理了 147 帧，仍只打开和关闭了一次会话。客户端结束时已有在途请求，两侧计数不要求相等。

[驱动](../kernel/linux-sirius/drivers/media/platform/qcom/sirius-icp/driver.c)把会话绑定到打开的文件。最后一个引用释放时立即清理。即使客户端持有句柄，约 1.5 秒没有新提交也会结束会话，下一次提交时重新建立。实机还验证了持有句柄空闲、异常退出、不同客户端互斥和关闭后重新打开。若后台仍有客户端持续取帧，会话会继续工作。

## 分段计时与像素对比

安装与 Sirius 0.7 匹配的 `libcamera-tools`。在手机的独立终端中运行以下命令，直接测试 libcamera 的 Photo 来源。环境变量只影响本次进程。运行中的 PipeWire 服务有自己的环境。

```sh
(
  export LD_LIBRARY_PATH=/mnt/sysmod/glue/libcamera/lib
  export LIBCAMERA_IPA_CONFIG_PATH=/run/sirius-glue/libcamera/ipa-0.7
  export LIBCAMERA_SIRIUS_PHOTO_SOURCES=1
  unset SIRIUS_PHOTO_CPU SIRIUS_PHOTO_CHECK SIRIUS_PHOTO_TRACE
  main=/base/soc@0/cci@ac4a000/i2c-bus@0/camera@10/photo
  SIRIUS_PHOTO_TRACE=1 cam -c "$main" -s role=viewfinder --capture=100 --metadata
)
```

可以替换最后一条 `cam` 命令，分别做以下检查。开关按变量是否存在判断，设为 `0` 也会启用。计时和像素对比分开跑。

| 用途 | 替换命令或预期输出 |
|---|---|
| GPU 分段计时 | 每张有一行 `Photo GPU raw_us=… bps_us=… rgba_us=…`。统计稳定阶段时跳过第一行。 |
| 同帧像素对比 | `SIRIUS_PHOTO_CHECK=1 cam -c "$main" -s role=viewfinder --capture=3` |
| 强制 CPU 处理 | `SIRIUS_PHOTO_CPU=1 cam -c "$main" -s role=viewfinder --capture=30` |

对比模式用同一组三帧分别计算校正后的 RAW10，再对同一份 BPS 输出计算 RGBA。每次成功打印 `Photo GPU RAW and RGBA match CPU`。实机主摄 5 组、副摄和前摄各 2 组均逐字节一致，RAW 行尾填充不参与比较。该检查验证计算一致性，不评价色彩偏好、对焦精度或与 MIUI 的画质差距。强制 CPU 只切换两段像素计算，仍使用新版 BPS 会话和取帧调度。

## 性能排查

| 现象 | 先检查什么 |
|---|---|
| 只看到三个来源 | 用 `wpctl status` 查看桌面会话。直接运行 `cam -l` 默认只枚举实体相机。检查两项用户服务的环境以及 `/dev/sirius-bps` 和原厂调校文件是否可读。 |
| 完全没有相机来源 | 先运行 `cam -l`。若同样为空，查看 `sudo dmesg` 中的 `camss`、`s5k-sirius` 和 `imx363`。CAMSS 需要三颗传感器都绑定。 |
| 没有 GPU 计时行 | 检查是否使用随镜像提供的库、相机 ID 是否以 `/photo` 结尾。普通预览、独立 `role=still` 和 `tune-main` 走不同路径。 |
| 出现 `Sirius Photo: using CPU` | 查看同一行的回退原因，检查程序对 `/dev/dri/renderD128` 的访问权限和 Mesa Turnip。没有 GPU 访问权限时仍能通过 CPU 取景。 |
| 每帧都重复开关 BPS | 检查相机库和内核是否配套，确认 `status` 有 `stream` 字段。旧驱动不支持流式请求时，客户端会回退到逐帧提交。 |
| 退出后仍显示 `stream=1` 或命令返回 75 | 用 `wpctl status` 查看仍在取流的应用。关闭占用者，等在途请求结束后再读状态。 |

```sh
systemctl --user show -p Environment pipewire wireplumber
journalctl --user -b -u pipewire -u wireplumber | grep -E 'Sirius Photo|Sirius factory|libcamera v'
```

[构建时](CAMERA.md#构建相机组件)需要主机上的 `glslangValidator` 和目标端 Vulkan 开发库。[Meson](../src/libcamera/src/libcamera/pipeline/simple/sirius/meson.build) 找不到任一依赖时会提示 `Sirius Photo: CPU only`。运行时需要 `libvulkan1`，启用 GPU 还需要支持 DMA-BUF 导入的 Turnip 驱动。可先运行[整机自检](TESTING.md)中的合成图检查，再单独进行实拍复测。
