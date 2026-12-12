#!/bin/bash
# Standalone ARM64 tools. Do not replace Debian's shared libraries.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(realpath -m "$SCRATCH/ffmpeg")
dest=$(realpath -m "$OUT_DIR/ffmpeg")
archive=${FFMPEG_ARCHIVE:-$work/ffmpeg_7.1.6.orig.tar.xz}
mkdir -p "$work"
if [[ ! -f "$archive" ]]; then
    echo "缺少 $archive，见 src/ffmpeg/README.md" >&2
    exit 1
fi
archive=$(realpath "$archive")
src=$(mktemp -d "$work/src.XXXXXXXX")
trap 'rm -rf -- "$src"' EXIT
tar --strip-components=1 -xf "$archive" -C "$src"
cd "$src"
patch -p1 --batch --fuzz=0 < "$here/venus-v4l2.patch"
opts=()
if [[ -n "$CROSS_COMPILE" ]]; then
    opts+=(--enable-cross-compile --arch=aarch64 --target-os=linux
           --cross-prefix="$CROSS_COMPILE" --pkg-config="${PKG_CONFIG:-${CROSS_COMPILE}pkg-config}")
fi
if [[ -n "${FFMPEG_CC:-}" ]]; then opts+=(--cc="$FFMPEG_CC"); fi
if [[ -n "${FFMPEG_LD:-}" ]]; then opts+=(--ld="$FFMPEG_LD"); fi
./configure "${opts[@]}" --disable-autodetect --enable-v4l2-m2m --enable-vaapi \
    --enable-libdrm --disable-xlib --disable-ffplay --disable-doc --disable-debug \
    --extra-version=sirius
make -j"${JOBS:-$(nproc)}" ffmpeg ffprobe
install -d "$dest"
install -m755 ffmpeg ffprobe "$dest/"
install -m644 COPYING.LGPLv2.1 "$dest/"

# Bundle the original source and our changes alongside the standalone tools.
mkdir "$src/source"
cp "$archive" "$src/source/ffmpeg_7.1.6.orig.tar.xz"
cp "$here"/{build.sh,README.md,venus-v4l2.patch} "$src/source/"
name=ffmpeg-7.1.6-sirius-arm64.tar.xz
tar -I 'xz -T4' -cf "$src/$name" -C "$dest" ffmpeg ffprobe COPYING.LGPLv2.1 -C "$src" source
install -m644 "$src/$name" "$dest/../$name"
