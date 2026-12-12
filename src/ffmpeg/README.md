# Sirius 版 FFmpeg 7.1.6

Debian 13 的 FFmpeg 7.1.6 在直接使用 V4L2 M2M 时缺少 P010 映射。
这里保留一份独立补丁，修复 Main10 的像素格式和 UV 偏移、Venus 在视频头解析期间丢包、
NV12 编码时多读对齐行以及输出画面尺寸错误。HEVC 和 VP9 结束时的固件问题还需要更新内核。

## 构建

Debian arm64 原生构建需要 `build-essential pkg-config libdrm-dev libva-dev patch xz-utils`。
从发行版取得 [FFmpeg 7.1.6 原始源码包](https://deb.debian.org/debian/pool/main/f/ffmpeg/ffmpeg_7.1.6.orig.tar.xz)，
放在 `workspace/build/ffmpeg/`。也可以指定 `FFMPEG_ARCHIVE`。在发行工程根目录运行：

```sh
./build.sh ffmpeg
```

交叉构建需要 arm64 的开发库、交叉编译器和指向目标平台的 pkg-config。
可设置 `CROSS_COMPILE`、`PKG_CONFIG`、`FFMPEG_CC` 和 `FFMPEG_LD`。
构建只启用 FFmpeg 内置功能和 V4L2 M2M、VA-API、DRM，未引入外部软件编码库如 libx265。
系统 FFmpeg 仍可独立使用。

## 使用

在手机上解开 `build/ffmpeg-7.1.6-sirius-arm64.tar.xz`，使用解包目录下的命令。
运行库由 Debian 提供，需安装 `libva2 libva-drm2 libdrm2`。例如：

```sh
./ffmpeg -c:v hevc_v4l2m2m -i input.mp4 -f null -
./ffmpeg -i input.mp4 -pix_fmt nv12 -c:v h264_v4l2m2m -bf 0 -b:v 4M output.mp4
```

从发行工程执行 `./scripts/test-venus-v4l2.sh /path/to/unpacked` 做硬件回归。
它使用 PATH 中带 libx264、libx265、libvpx 的发行版 ffmpeg 生成样本。

归档内 `source/` 含原始源码、补丁和构建脚本。单独在解包目录中原生重建：

```sh
mkdir -p workspace/build/tmp
TMPDIR="$PWD/workspace/build/tmp" SCRATCH="$PWD/workspace/build" OUT_DIR="$PWD/build" \
  CROSS_COMPILE='' FFMPEG_ARCHIVE="$PWD/source/ffmpeg_7.1.6.orig.tar.xz" bash source/build.sh
```
