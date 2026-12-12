#!/bin/bash
# Run on Sirius. Debian FFmpeg generates the reference clips, while the
# self-contained FFmpeg under test handles V4L2, including P010.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
bin=${1:-${OUT_DIR:-$repo/build}/ffmpeg}
scratch=${SCRATCH:-$repo/workspace/build}
mkdir -p "$scratch"
work=$(mktemp -d "$scratch/venus-v4l2.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
ff=(timeout -k 3 45 "$bin/ffmpeg" -nostdin -v error -xerror -filter_threads 1)
ref=(timeout -k 3 60 ffmpeg -nostdin -v error -xerror -filter_threads 1 -f lavfi
     -i testsrc2=size=1280x720:rate=30 -frames:v 60 -g 30 -threads:v 3)
"${ref[@]}" -c:v libx264 -preset veryfast -bf 2 "$work/h264.mp4"
for fmt in yuv420p yuv420p10le; do
    "${ref[@]}" -c:v libx265 -preset ultrafast -pix_fmt "$fmt" \
        -x265-params log-level=error:pools=2:frame-threads=1:bframes=2:b-adapt=0 "$work/hevc-$fmt.mp4"
done
"${ref[@]}" -c:v libvpx-vp9 -deadline realtime -cpu-used 6 -lag-in-frames 0 "$work/vp9.webm"

# Let both decoders run to EOF, including the final frame. Check visible
# pixels after converting the semi-planar hardware result to the reference.
for file in h264.mp4 hevc-yuv420p.mp4 hevc-yuv420p10le.mp4 vp9.webm; do
    codec=${file%%[-.]*}
    fmt=yuv420p
    if [[ $file == *10le* ]]; then fmt=yuv420p10le; fi
    # Exercise backpressure during the initial source-change notification.
    "${ff[@]}" -c:v "${codec}_v4l2m2m" -num_output_buffers 4 -i "$work/$file" -i "$work/$file" \
        -filter_complex_threads 1 \
        -filter_complex "[0:v]format=$fmt[hw];[hw][1:v]psnr=stats_file=-:repeatlast=0" \
        -progress "$work/progress" -f null - |
        awk '/psnr_avg:inf/ {n++} END {if (n != 60) {print "Exact frames:", n+0; exit 1}}'
    grep -qx 'progress=end' "$work/progress"
    grep -qx 'frame=60' "$work/progress"
    echo "PASS $file (60 frames including drain)"
done

# Opening the encoder immediately after VP9 also exercises firmware health.
for size in 1280x720 854x480; do
    for codec in h264 hevc; do
        out=$work/$size.$codec
        "${ff[@]}" -f lavfi -i "testsrc2=size=$size:rate=30" -frames:v 30 \
            -pix_fmt nv12 -c:v "${codec}_v4l2m2m" -bf 0 -g 15 -b:v 4M "$out"
        actual=$(timeout 15 "$bin/ffprobe" -v error -select_streams v:0 -count_frames \
            -show_entries stream=width,height,nb_read_frames -of csv=p=0:s=x "$out")
        [[ "$actual" = "${size}x30" ]] || { echo "Unexpected output $actual" >&2; exit 1; }
        echo "PASS $codec encode $size (30 frames)"
    done
done
