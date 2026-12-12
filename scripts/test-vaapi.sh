#!/bin/bash
# Run on Sirius with the unpacked driver. No system-wide driver selection.
set -euo pipefail
concurrent=0
if [[ ${1:-} = --concurrent ]]; then
  concurrent=1
  shift
fi
repo=$(cd "$(dirname "$0")/.." && pwd)
export LIBVA_DRIVERS_PATH=${1:-${OUT_DIR:-$repo/build}/vaapi}
unset LIBVA_DRIVER_NAME VENUS_VAAPI_EXPERIMENTAL_HEVC_DECODE VENUS_VAAPI_FORCE_COPY VENUS_VAAPI_SYNC
device=/dev/dri/renderD128
scratch=${SCRATCH:-$repo/workspace/build}
mkdir -p "$scratch"
work=$(mktemp -d "$scratch/test-vaapi.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT

vainfo --display drm --device "$device" | tee "$work/profiles"
for profile in HEVCMain HEVCMain10; do
  grep -Eq "VAProfile$profile[[:space:]]*:[[:space:]]*VAEntrypointVLD" "$work/profiles" || {
    echo "Missing VA-API decode profile $profile" >&2
    exit 1
  }
done
ff=(timeout 45 ffmpeg -hide_banner -nostdin -nostats -xerror -v error)

# Require VA frames and compare every download with software decode.
check_decode() {
  local clip=$1 hw=$2 sw=$3 memory=$4
  local -a trace=()
  if command -v strace >/dev/null; then
    trace=(strace -f -e trace=ioctl -o "$work/trace")
  fi
  "${trace[@]}" "${ff[@]}" -hwaccel vaapi -hwaccel_device "$device" \
    -hwaccel_output_format vaapi -i "$clip" -i "$clip" \
    -filter_complex "[0:v]hwdownload,format=$hw,format=$sw[hw];[hw][1:v]psnr=stats_file=-:shortest=1" \
    -f null - | awk '/psnr_avg:inf/ { matches++ } END { exit matches != 30 }' || {
      echo "Hardware and software decode differed or missed frames for $clip" >&2
      exit 1
    }
  if (( ${#trace[@]} )); then
    grep -Eq "VIDIOC_DQBUF.*VIDEO_CAPTURE_MPLANE.*MEMORY_$memory.*= 0" "$work/trace" || {
      echo "No successful $memory capture dequeue for $clip" >&2
      exit 1
    }
  fi
  echo "PASS ${clip##*/} ($hw, 30 frames, force_copy=${VENUS_VAAPI_FORCE_COPY:-0})"
}

# Use B frames and a Main10 width where byte and pixel alignment differ.
for sw in yuv420p yuv420p10le; do
  hw=nv12
  size=1280x720
  if [[ "$sw" = yuv420p10le ]]; then hw=p010le; size=800x480; fi
  clip=$work/hevc-$sw.mp4
  "${ff[@]}" -f lavfi -i "testsrc2=size=$size:rate=30" -frames:v 30 \
    -c:v libx265 -preset ultrafast -pix_fmt "$sw" -g 15 \
    -x265-params log-level=error:pools=2:frame-threads=1:bframes=2:b-adapt=0 "$clip"
  check_decode "$clip" "$hw" "$sw" DMABUF
  VENUS_VAAPI_FORCE_COPY=1 check_decode "$clip" "$hw" "$sw" MMAP
done

# Test the discard path separately. A client sending frames to null need
# never call vaSyncSurface, but closing must still retire every DMA-BUF.
if command -v strace >/dev/null; then
  for sync in 0 1; do
    VENUS_VAAPI_SYNC=$sync strace -fz -e trace=ioctl -o "$work/queue" \
      "${ff[@]}" -threads:v 1 -hwaccel vaapi -hwaccel_device "$device" \
      -hwaccel_output_format vaapi -i "$work/hevc-yuv420p.mp4" -f null -
    awk -v sync="$sync" '
      /VIDIOC_QBUF, .*VIDEO_CAPTURE_MPLANE.*MEMORY_DMABUF/ { sent++; depth++; if (depth > peak) peak = depth }
      /VIDIOC_DQBUF, .*VIDEO_CAPTURE_MPLANE.*MEMORY_DMABUF/ { depth--; if (depth < 0) exit 1 }
      END {
        print "HEVC DMA-BUF sync=" sync ", queued=" sent ", peak=" peak ", pending=" depth
        if (sent != 30 || depth || peak > 4 || (sync ? peak != 1 : peak < 2)) exit 1
      }
    ' "$work/queue"
  done
fi

# Export to DRM PRIME, including reuse of previously exported surfaces.
"${ff[@]}" -hwaccel vaapi -hwaccel_device "$device" -hwaccel_output_format vaapi \
  -i "$work/hevc-yuv420p10le.mp4" -vf hwmap=mode=read,format=drm_prime \
  -progress pipe:1 -f null - | grep -x 'frame=30' >/dev/null
echo "PASS Main10 DRM PRIME export"

# Reopen the encoder after HEVC decode and check both stride and height padding.
for size in 640x480 1280x720 854x480; do
  clip=$work/h264-$size.mp4
  "${ff[@]}" -vaapi_device "$device" -f lavfi \
    -i "testsrc2=size=$size:rate=30" -frames:v 30 -vf format=nv12,hwupload \
    -c:v h264_vaapi -bf 0 -g 15 -b:v 4M "$clip"
  result=$(ffprobe -v error -select_streams v:0 -count_frames \
    -show_entries stream=width,height,nb_read_frames -of csv=p=0:s=x "$clip")
  if [[ "$result" != "${size}x30" ]]; then
    echo "Expected ${size}x30, got $result" >&2
    exit 1
  fi
  check_decode "$clip" nv12 yuv420p DMABUF
done

# Only run on a kernel with the SDM670 Venus scheduling fix.
if (( ! concurrent )); then exit 0; fi

for src in "$work/hevc-yuv420p.mp4" "$work/h264-1280x720.mp4"; do
  for codec in h264 hevc; do
    out=$work/${src##*/}-$codec.mp4
    "${ff[@]}" -hwaccel vaapi -hwaccel_device "$device" -hwaccel_output_format vaapi \
      -i "$src" -c:v "${codec}_vaapi" -bf 0 -g 15 -b:v 4M "$out"
    result=$(ffprobe -v error -select_streams v:0 -count_frames \
      -show_entries stream=codec_name,width,height,nb_read_frames -of csv=p=0 "$out")
    [[ "$result" = "$codec,1280,720,30" ]] || { echo "Unexpected stream $result" >&2; exit 1; }
    echo "PASS ${src##*/} -> $codec (720p, 30 frames)"
  done
done

# Two 720p240 reservations exceed the Sirius clock budget. Throttle the
# producer so the first session stays active without feeding 240 fps.
enc=("${ff[@]}" -filter_threads 1 -vaapi_device "$device" -f lavfi)
args=(-i testsrc2=size=1280x720:rate=240 -vf format=nv12,hwupload \
      -c:v h264_vaapi -async_depth 1 -bf 0 -g 30 -b:v 5M)
"${enc[@]}" -readrate 0.04 "${args[@]}" -progress "$work/progress" \
  -frames:v 120 "$work/first.mp4" &
first=$!
for ((n=0; n<100; n++)); do
  if grep -qs '^frame=[1-9]' "$work/progress"; then break; fi
  if ! kill -0 "$first" 2>/dev/null; then break; fi
  sleep 0.1
done
rc=0
"${enc[@]}" "${args[@]}" -frames:v 4 "$work/second.mp4" 2>"$work/second.log" || rc=$?
wait "$first"
if (( rc == 0 )) || ! grep -q '34 (HW busy now)' "$work/second.log"; then
  cat "$work/second.log" >&2
  echo "Expected VA_STATUS_ERROR_HW_BUSY from the second encoder" >&2
  exit 1
fi
"${enc[@]}" "${args[@]}" -frames:v 12 "$work/retry.mp4"
for pair in first:120 retry:12; do
  frames=$(ffprobe -v error -select_streams v:0 -count_frames \
    -show_entries stream=nb_read_frames -of csv=p=0 "$work/${pair%:*}.mp4")
  [[ "$frames" = "${pair#*:}" ]] || { echo "Unexpected frame count $frames" >&2; exit 1; }
done
echo "PASS concurrent encoder rejected with HW_BUSY and retry succeeded"
