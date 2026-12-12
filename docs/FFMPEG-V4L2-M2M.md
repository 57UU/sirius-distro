# FFmpeg V4L2 M2M 编码与非 32 对齐高度

用 Debian 自带的 FFmpeg 走 `h264_v4l2m2m` / `hevc_v4l2m2m` 硬编，画面高度不是 32 的倍数时（例如 1280×720），ffmpeg 会段错误，或者输出的画面尺寸不对。

## 原因

Venus 硬件要求编码缓冲区高度按 32 行对齐：请求 720 行，驱动实际分配 736 行。
FFmpeg 的 V4L2 M2M 封装没有按对齐后的缓冲区布局处理：

- 找 UV 平面时用的还是可见高度，位置算错，同时多读了输入帧里不存在的对齐行，越界后段错误。
- 没有用 `VIDIOC_S_SELECTION` 告诉驱动可见区域，编码出来的尺寸跟着缓冲区走。

## 上游状态

这是 FFmpeg 用户态的 bug，内核和 Venus 驱动没有问题。上游已经在 9.1 之后的版本修复。
Debian 13 的软件仓库仍在提供 FFmpeg 7.1.6，还没收到这个修复；稳定版仓库不会跨大版本升级，所以 `apt install ffmpeg` 装到的版本仍然有这个问题。

## 解决方案

**方案一：VA-API**

Debian 自带的 FFmpeg 通过 VA-API 调用 Venus，不走 V4L2 M2M 这段代码，对齐和裁剪由 VA-API 驱动处理，非对齐高度可以直接编。
系统的 Venus VA-API 驱动随 system 镜像提供，新 rootfs 默认装了 `libva2`、`libva-drm2`。用法见 [VA-API](VENUS-NOTES.md#4-va-api)。

**方案二：Sirius 版 FFmpeg**

把上游修复回移到 7.1.6 的独立构建，不替换系统里的 FFmpeg 和运行库。在仓库根目录：

```bash
./build.sh ffmpeg
```

产物 `build/ffmpeg-7.1.6-sirius-arm64.tar.xz` 拷到手机解包，直接用目录里的 `ffmpeg`：

```bash
./ffmpeg -i input.mp4 -pix_fmt nv12 -c:v h264_v4l2m2m -bf 0 -b:v 4M output.mp4
```

源码包位置、交叉编译和回归测试见 [src/ffmpeg/README.md](../src/ffmpeg/README.md)。
这份补丁还修了 Main10 解码的 P010 映射和 Venus 解析视频头时丢包的问题。
