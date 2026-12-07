# libssc（上游源码 + 本地补丁，不 vendor）

上游：https://codeberg.org/DylanVanAssche/libssc  
锁定基线版本：`v0.4.4`（对应 [glue/lib/libssc.so.2](../../glue/lib/libssc.so.2)）

## 为什么需要本地补丁

小米 8 SE（sirius）的 `ams TMD2725` 距离传感器已在 SSC 注册（`amsTMD2725PROX__`），
并能通过 `msg_id = 1025`（`SSC_MSG_REPORT_MEASUREMENT`）正常上报测量事件。  
但上游 `libssc v0.4.4` 将 `msg_id == 1025` 的距离消息硬编码为小米 `davinci`
（Redmi K20 超声波距感）的私有格式 `SscProximityResponseDavinci`，导致在 sirius 上解包失败：

```text
Failed to unpack Xiaomi Davinci proximity measurement message
```

本地补丁放在同目录 `patches/` 下，在保留上游 `SscProximityResponse`（769）和
`SscProximityResponseDavinci`（1025）行为的同时，兼容 `tmd2725` 上报格式。
若后续上游合入该支持，升级基线版本后删除对应补丁即可。

## 获取源码与构建（Debian trixie arm64 / 容器环境）

构建依赖：`meson`、`ninja-build`、`protobuf-c-compiler`、`protobuf-compiler`、
`libprotobuf-c-dev`、`libglib2.0-dev`、`libqmi-glib-dev`、`libqrtr-glib-dev`、`python3-dev`
（运行 `meson test` 另需 `python3-protobuf`、`python3-gi`）。

```bash
git clone --depth 1 --branch v0.4.4 https://codeberg.org/DylanVanAssche/libssc.git
cd libssc
git apply ../patches/*.patch
meson setup _build --buildtype=release
meson compile -C _build
```

编译产物位于 `_build/src/libssc.so.2`（以及 `_build/src/ssccli`）。更新到仓库前，
先做 `strip --strip-unneeded _build/src/libssc.so.2` 并替换 `glue/lib/libssc.so.2`，
再运行 `./build.sh kernel` 打包（构建脚本会自动写 RPATH）。
