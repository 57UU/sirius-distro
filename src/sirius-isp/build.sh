#!/bin/bash
# SPDX-License-Identifier: MIT
# Invoked through ./build.sh libcamera or ./build.sh kernel.
set -euo pipefail
repo=$(cd "$(dirname "$0")/../.." && pwd)
src=$repo/src/libcamera
work=$SCRATCH/libcamera
prefix=/mnt/sysmod/glue/libcamera
out=$OUT_DIR/libcamera
mkdir -p "$work/include/linux"
if [[ -x "$work/host-tools/usr/bin/glslangValidator" ]]; then
    export PATH="$work/host-tools/usr/bin:$PATH"
fi
if [[ -x "$work/venv/bin/meson" ]]; then
    export PATH="$work/venv/bin:$PATH"
fi
if [[ ! -f "$src/meson.build" ]]; then
    echo '缺少 libcamera 源码，请运行 git submodule update --init src/libcamera' >&2
    exit 1
fi
if ! command -v meson >/dev/null || ! command -v ninja >/dev/null; then
    echo '构建 libcamera 需要 Meson 和 Ninja，工具链配置见 docs/CAMERA.md' >&2
    exit 1
fi
uapi=${KERNEL_SRC:-$repo/kernel/linux-sirius}/include/uapi/linux/sirius_bps.h
install -C -m 644 "$uapi" "$work/include/linux/"
cross=${LIBCAMERA_CROSS_FILE:-}
if [[ -z $cross && $HOST_ARCH != aarch64 && $HOST_ARCH != arm64 ]]; then
    if [[ -e $work/clang-arm64.ini ]]; then
        cross=$work/clang-arm64.ini
    else
        command -v dpkg-architecture >/dev/null || {
            echo '请安装 dpkg-dev 或设置 LIBCAMERA_CROSS_FILE，见 docs/CAMERA.md' >&2
            exit 1
        }
        cross=$work/debian-arm64.ini
        meson env2mfile --cross --debarch arm64 -o "$cross"
    fi
fi
args=()
if [[ -n "$cross" ]]; then args+=(--cross-file "$cross"); fi
meson setup --reconfigure "${args[@]}" "$work/build" "$src" \
    --prefix="$prefix" --libdir=lib --libexecdir=libexec --sysconfdir=/etc \
    --buildtype=release --wrap-mode=nofallback -Dstrip=true -Dwerror=false \
    -Dsirius=true -Dcpp_args="-I$work/include" -Dpipelines=simple,uvcvideo -Dipas=simple \
    -Dudev=enabled -Dsoftisp-gpu=enabled \
    -Dcam=disabled -Dqcam=disabled -Dgstreamer=disabled -Dv4l2=disabled \
    -Dpycamera=disabled -Ddocumentation=disabled -Dlc-compliance=disabled \
    -Dapps-output-dng=disabled -Dlibdw=disabled -Dlibunwind=disabled -Dtracing=disabled
meson compile -C "$work/build" -j "${JOBS:-8}"
dest=$(mktemp -d "$work/install.XXXXXXXX")
trap 'rm -rf -- "$dest"' EXIT
meson install --no-rebuild -C "$work/build" --destdir "$dest"
tree=$dest$prefix
# Only runtime files belong in glue. Never merge a previous build's IPA.
rm -rf "$tree/include" "$tree/lib/pkgconfig"
rm -f "$tree/bin/libcamera-bug-report" "$tree/lib/libcamera.so" "$tree/lib/libcamera-base.so"
test -x "$tree/bin/sirius-isp"
test -f "$tree/lib/libcamera/ipa/ipa_soft_simple.so"
rm -rf -- "$out"
cp -a "$tree" "$out"
echo "Installed libcamera runtime in $out"
