# 构建

本工程在 Linux 主机上交叉构建，不依赖手机、Android SDK 或原厂 vendor 镜像。

## 命令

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

## 产物与目录

- 最终产物在 `build/`。
- 日志在 `workspace/build/logs/`
- base、initrd、U-Boot 在 `workspace/build/`

`/tmp` 是 tmpfs 时可减少包安装的同步写盘等待；GNOME 构建和打包同时占用约 8–10 GiB。

## 内核构建与配置

`./build.sh kernel` 在 `kernel/linux-sirius/` 增量构建 Image、Sirius DTB 和模块，再生成 system 分区镜像及发布归档。

首次构建没有 `.config` 时使用 `sdm710-xiaomi-sirius_defconfig`（位于 `kernel/linux-sirius/arch/arm64/configs/`），其中已经启用：

```text
CONFIG_VIDEO_IMX363=m
CONFIG_VIDEO_S5K_SIRIUS=m
CONFIG_VIDEO_QCOM_SIRIUS_ICP=m
```

`build.sh` 只在 `.config` 不存在时才套用 defconfig，而 `.config` 是本地构建产物，不在版本库里。旧 `.config` 里还没有这三项时，Kconfig 会取默认值 n（`VIDEO_S5K_SIRIUS` 的 `default m` 也依赖前两项），相机模块不会被编译；CAMSS 的异步通知器要等三颗传感器全部绑定后才执行 complete，注册 CSID/VFE 视频节点和传感器链路，少一颗整张媒体图都不会出现。因此沿用旧配置时必须手动启用这三项，或者直接删掉 `.config` 让构建重新套用 defconfig。

`kernel` 目标需要 `patchelf`、GNU `tar` 和 `xz`，并须通过 `sudo ./build.sh kernel` 或免密 sudo 取得 root 权限。镜像里的 glue 必须是 root 所有。内核构建会编译 `src/libcamera` 子模块并打包相机运行库，依赖与交叉编译配置见[相机组件构建](CAMERA.md#构建相机组件)。

system 镜像包含 Venus VA-API 驱动。新构建的 GNOME 和 Server rootfs 默认安装 `libva2`、`libva-drm2` 和 `vainfo`，可直接运行 `vainfo --display drm --device /dev/dri/renderD128`，详见 [VA-API](VENUS-NOTES.md#4-va-api)。

设备守护进程依赖 rootfs 的 glibc（≥2.38）和 GLib 家族。VA-API 插件使用 Debian 的 libva、libdrm 和 C++ 运行库，见 [KERNEL-IMG-STORE.md](KERNEL-IMG-STORE.md) §4。
