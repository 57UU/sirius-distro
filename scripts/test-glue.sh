#!/bin/bash
# test-glue.sh: host-side offline test for the system-partition glue layer.
#
# Exercises the unit generator and early runtime setup against a throwaway
# glue tree. Factory data and /etc are fixtures; no partition is mounted.
#
# Usage: ./scripts/test-glue.sh
set -euo pipefail

DISTRO=$(cd "$(dirname "$0")/.." && pwd)
GENMAN=$DISTRO/kernel/gen-glue-manifest.sh
GEN=$DISTRO/glue/scripts/sirius-kernel-glue
SETUP=$DISTRO/glue/scripts/sirius-glue-setup
mkdir -p "$DISTRO/workspace/build/tmp"
TMP=$(mktemp -d "${TMPDIR:-$DISTRO/workspace/build/tmp}/test-glue.XXXXXX")
trap 'rm -rf "$TMP"' EXIT

pass=0
fail=0
ok()   { pass=$((pass + 1)); }
bad()  { fail=$((fail + 1)); echo "FAIL: $*"; }
check() {
    local what=$1; shift
    if "$@"; then ok; else bad "$what"; fi
}

# ---- fixture: copy of the real glue tree, manifest generated for it --------
FIX=$TMP/glue
cp -a "$DISTRO/glue/." "$FIX/"
chmod 755 "$FIX"/bin/* "$FIX"/scripts/*
bash "$GENMAN" "$FIX" "$FIX/manifest" >/dev/null
check "manifest generated" test -s "$FIX/manifest"
check "camera CLI present" test -x "$FIX/scripts/sirius-isp"
check "camera CLI usage without camera access" "$FIX/scripts/sirius-isp" --help
check "camera boot profiles use native tool" grep -Fxq \
    'ExecStart=/mnt/sysmod/glue/libcamera/bin/sirius-isp configure-ipa' "$FIX/units/sirius-camera-ipa.service"
check "no legacy ISP scripts shipped" test ! -d "$FIX/isp"
check "no duplicate ISP vendor mount" test -z "$(grep 'sirius-isp-vendor' "$FIX/manifest" || :)"

# ---- 1. happy path: every manifest record turns into the expected symlink ---
OUT=$TMP/out1
RUN=$TMP/run1
ETC=$TMP/etc
PERSIST=$TMP/persist
BT=$TMP/bluetooth
mkdir -p "$OUT" "$RUN" "$ETC/systemd/network" "$PERSIST/audio" "$PERSIST/wlan_bt" "$BT/image"
# Type 4 wrapper, BT block with one BD_ADDR tag, then a separate FM block.
printf '\x04\x1a\0\0\x02\x12\0\0\x02\0\x06\0' > "$BT/image/crnv21.bin"
printf '\0\0\0\0\0\0\0\0ABCDEF\x03\0\0\0' >> "$BT/image/crnv21.bin"
cp "$BT/image/crnv21.bin" "$TMP/stock.bin"
printf '\xA4\x10\x00\x22\x33\x44' > "$PERSIST/wlan_bt/bt.mac"
printf 'this handset\n' > "$PERSIST/audio/tas2557_cal.bin"
printf 'wlan0=025755085e10\n' > "$PERSIST/wlan_mac.bin"
LEGACY=$ETC/systemd/network/10-wlan0.link
DROP=$RUN/systemd/network/10-wlan0.link.d/50-factory-mac.conf
printf '[Match]\nOriginalName=wlan0\n\n[Link]\nMACAddress=02:57:55:08:5e:10\n' > "$LEGACY"
setup_runtime() {
    SIRIUS_GLUE_ROOT=$FIX SIRIUS_GLUE_RUN_ROOT=$RUN \
        SIRIUS_GLUE_ETC_ROOT=$ETC SIRIUS_GLUE_PERSIST_ROOT=$PERSIST \
        SIRIUS_GLUE_BLUETOOTH_ROOT=$BT \
        sh "$SETUP" 2>/dev/null
}
SIRIUS_GLUE_ROOT=$FIX SIRIUS_GLUE_RUN_ROOT=$RUN \
    sh "$GEN" "$OUT" 2>/dev/null
check "generator exit 0 on valid manifest" test -d "$OUT"
check "generator writes no runtime config" test -z "$(find "$RUN" -mindepth 1 -print -quit)"
setup_runtime
for service in wireplumber pipewire; do
    check "$service uses bundled libcamera" grep -Fxq \
        'Environment=LD_LIBRARY_PATH=/mnt/sysmod/glue/libcamera/lib' \
        "$RUN/systemd/user/$service.service.d/70-sirius-camera.conf"
    check "$service enumerates explicit photo sources" grep -Fxq \
        'Environment=LIBCAMERA_SIRIUS_PHOTO_SOURCES=1' \
        "$RUN/systemd/user/$service.service.d/70-sirius-camera.conf"
done
photo_rules=$RUN/sirius-glue/xdg/wireplumber/wireplumber.conf.d/71-sirius-photo.conf
for sensor in 10 18 2d; do
    check "separate camera@$sensor photo source" grep -Fq "camera@$sensor/photo" "$photo_rules"
done
for rule in 'SUBSYSTEM=="media", KERNELS=="acb3000.isp"' \
            'SUBSYSTEM=="video4linux", KERNELS=="acb3000.isp"' \
            'SUBSYSTEM=="video4linux", KERNELS=="ac4a000.cci"' \
            'SUBSYSTEM=="dma_heap", KERNEL=="system"' \
            'SUBSYSTEM=="misc", KERNEL=="sirius-bps"'; do
    check "local camera access $rule" grep -Fxq "$rule, MODE=\"0666\"" \
        "$RUN/udev/rules.d/70-sirius-camera.rules"
done
CAL=$RUN/sirius-glue/tas2557_cal.bin
check "speaker calibration from persist" grep -qx 'this handset' "$CAL"
check "speaker calibration is private" test "$(stat -c %a "$CAL")" = 600
rm "$PERSIST/audio/tas2557_cal.bin"
setup_runtime
check "missing calibration clears stale copy" test ! -e "$CAL"
check "factory MAC drop-in" grep -qx 'MACAddress=02:57:55:08:5e:10' "$DROP"
check "factory MAC disables generated MAC policy" grep -qx 'MACAddressPolicy=none' "$DROP"
check "drop-in contains no Match override" test "$(grep -c '^\[Match\]' "$DROP" || true)" = 0
check "exact legacy .link migrated" test ! -e "$LEGACY"

NVM=$RUN/sirius-glue/crnv21.bin
ADDR=$RUN/sirius-glue/bt.addr
cp "$TMP/stock.bin" "$TMP/expected.bin"
dd if="$PERSIST/wlan_bt/bt.mac" of="$TMP/expected.bin" bs=1 seek=20 conv=notrunc status=none
check "NVM changes only the six address bytes" cmp -s "$NVM" "$TMP/expected.bin"
check "NVM is private" test "$(stat -c %a "$NVM")" = 600
check "reprobe uses the same address" grep -Fxq 'A4:10:00:22:33:44' "$ADDR"
check "original Bluetooth NVM stays unchanged" cmp -s "$BT/image/crnv21.bin" "$TMP/stock.bin"
for bad_addr in '\0\0\0\0\0\0' '\xff\xff\xff\xff\xff\xff' 'short' ''; do
    printf '%b' "$bad_addr" > "$PERSIST/wlan_bt/bt.mac"
    setup_runtime
    check "invalid address uses fallback" grep -Fxq '02:57:55:08:5E:02' "$ADDR"
    check "NVM has the fallback address" test "$(od -An -tx1 -j20 -N6 "$NVM" | tr -d ' \n')" = 025755085e02
done
rm "$PERSIST/wlan_bt/bt.mac"
printf '\x03' | dd of="$BT/image/crnv21.bin" bs=1 seek=8 conv=notrunc status=none
setup_runtime
check "unexpected tag clears stale NVM" test ! -e "$NVM"
head -c 25 "$TMP/stock.bin" > "$BT/image/crnv21.bin"
setup_runtime
check "truncated NVM is rejected" test ! -e "$NVM"
rm "$BT/image/crnv21.bin"
setup_runtime
check "missing factory NVM is nonfatal" test ! -e "$NVM"
cp "$TMP/stock.bin" "$BT/image/crnv21.bin"
setup_runtime
check "missing persist address uses fallback" grep -Fxq '02:57:55:08:5E:02' "$ADDR"

units=0
while read -r kind a b; do
    case "$kind" in
        unit)
            units=$((units + 1))
            check "unit link ${a##*/}" test -L "$OUT/${a##*/}"
            check "unit link target ${a##*/}" test "$(readlink "$OUT/${a##*/}")" = "$FIX/$a"
            ;;
        dropin)
            check "dropin link $a ${b##*/}" test -L "$OUT/$a.d/${b##*/}"
            ;;
        wants)
            check "wants link $a $b" test -L "$OUT/$a.wants/$b"
            ;;
        run)
            check "run link $a ${b##*/}" test -L "$RUN/$a/${b##*/}"
            ;;
    esac
done < "$FIX/manifest"
check "at least one unit linked" test "$units" -gt 0

for target in multi-user.target system-update.target; do
    check "ADSP sensor listener enabled for $target" test \
        "$OUT/$target.wants/sirius-sensors.service" -ef "$FIX/units/sirius-sensors.service"
done
check "wait for late FastRPC registration" grep -Fxq \
    'ExecCondition=/usr/bin/udevadm wait --timeout=10 /dev/fastrpc-adsp-secure' "$OUT/sirius-sensors.service"
check "no early FastRPC check before the wait" test -z \
    "$(grep -Fx 'ConditionPathExists=/dev/fastrpc-adsp-secure' "$OUT/sirius-sensors.service" || :)"

check "charge limit CLI shipped" test -x "$FIX/scripts/sirius-charge-limit"
check "charge limit restore enabled at boot" test -L "$OUT/multi-user.target.wants/sirius-charge-limit.service"
check "skip restore without saved thresholds" grep -Fxq \
    'ConditionPathExists=/etc/sirius/charge-limit.json' "$OUT/sirius-charge-limit.service"
check "wait for charger without polling daemon" grep -Fxq \
    'ExecStartPre=/usr/bin/udevadm wait --timeout=15 /sys/class/power_supply/pm660-charger /sys/class/power_supply/qcom-battery' "$OUT/sirius-charge-limit.service"
check "UPower defaults to 75/80 on the battery" grep -Fxq 'ENV{CHARGE_LIMIT}="75,80"' \
    "$RUN/udev/rules.d/70-sirius-battery.rules"
check "UPower preset limited to qcom-battery" grep -Fq 'KERNEL!="qcom-battery"' \
    "$RUN/udev/rules.d/70-sirius-battery.rules"
check "UPower custom preset" grep -Fq 'IMPORT{file}="/etc/sirius/charge-limit.upower"' \
    "$RUN/udev/rules.d/70-sirius-battery.rules"
check "restore thresholds with glue CLI" grep -Fxq \
    'ExecStart=/mnt/sysmod/glue/scripts/sirius-charge-limit apply' "$OUT/sirius-charge-limit.service"
check "glue commands tmpfiles rule linked" test -L "$RUN/tmpfiles.d/sirius-commands.conf"
check "charge limit CLI in PATH" grep -Eq \
    '^L /usr/local/bin/sirius-charge-limit[[:space:]]+- - - - /mnt/sysmod/glue/scripts/sirius-charge-limit$' \
    "$FIX/tmpfiles.d/sirius-commands.conf"
check "glue binary in PATH" grep -Eq \
    '^L /usr/local/bin/sirius-remodeset[[:space:]]+- - - - /mnt/sysmod/glue/bin/sirius-remodeset$' \
    "$FIX/tmpfiles.d/sirius-commands.conf"

# The VA driver lives in the system image. libva looks under /usr on
# userdata, where a distribution driver or a user override may already exist.
check "VA-API tmpfiles rule linked" test -L "$RUN/tmpfiles.d/sirius-vaapi.conf"
check "VA-API standalone MSM alias" test "$(readlink "$FIX/vaapi/msm_drv_video.so")" = venus_drv_video.so
if command -v systemd-tmpfiles >/dev/null; then
    VA_ROOT=$TMP/va-root
    DRI=$VA_ROOT/usr/lib/aarch64-linux-gnu/dri
    mkdir -p "$VA_ROOT/run/tmpfiles.d" "$DRI"
    cp -L "$RUN/tmpfiles.d/sirius-vaapi.conf" "$VA_ROOT/run/tmpfiles.d/"
    va_links() { systemd-tmpfiles --create --root="$VA_ROOT" sirius-vaapi.conf; }
    check "VA-API tmpfiles setup" va_links
    for name in msm venus; do
        link=$DRI/${name}_drv_video.so
        check "libva $name resolves to glue" test "$(readlink "$link")" = /mnt/sysmod/glue/vaapi/venus_drv_video.so
        rm -f "$link"
    done
    touch "$DRI/msm_drv_video.so"
    ln -s /custom/driver.so "$DRI/venus_drv_video.so"
    check "VA-API tmpfiles with overrides" va_links
    check "preserve packaged VA driver" test -f "$DRI/msm_drv_video.so"
    check "preserve custom VA symlink" test "$(readlink "$DRI/venus_drv_video.so")" = /custom/driver.so
fi

# tmp.mount is masked by the store's /dev/null symlink, so the phone uses
# the /tmp directory on userdata instead of mounting a memory filesystem.
check "tmp.mount resolves to a mask" test "$(readlink -f "$OUT/tmp.mount")" = /dev/null
# --root keeps this read-only query offline; SYSTEMD_UNIT_PATH makes it use
# the actual generator output without touching the host's system manager.
if command -v systemctl >/dev/null; then
    state=$(SYSTEMD_UNIT_PATH="$OUT" systemctl --root=/ is-enabled tmp.mount 2>/dev/null || true)
    check "systemd recognizes generated tmp.mount mask" test "$state" = masked
fi

# Every units.enable entry must have produced a .wants link.
while read -r unit target rest; do
    case "${unit:-}" in ''|\#*) continue ;; esac
    check "enablement link $target/$unit" test -L "$OUT/$target.wants/$unit"
done < "$FIX/units.enable"

# Sanity: the generator must not have leaked anything into the fixture.
check "fixture units untouched" test ! -e "$FIX/manifest.bak"

# ---- 2. unknown record kinds are ignored, other records still applied ------
OUT2=$TMP/out2
mkdir -p "$OUT2"
{ cat "$FIX/manifest"; echo "futurekind whatever here"; } > "$FIX/manifest.unknown"
cp -f "$FIX/manifest.unknown" "$TMP/manifest.keep"
cp -f "$TMP/manifest.keep" "$FIX/manifest"
SIRIUS_GLUE_ROOT=$FIX SIRIUS_GLUE_RUN_ROOT=$RUN sh "$GEN" "$OUT2" 2>/dev/null
check "unknown kind: exit 0" test -d "$OUT2"
check "unknown kind: units still linked" test "$(find "$OUT2" -maxdepth 1 -type l | wc -l)" -gt 0
cp -f "$TMP/manifest.keep" "$FIX/manifest"

# ---- 3. ABI mismatch: fail open, link nothing ------------------------------
OUT3=$TMP/out3
mkdir -p "$OUT3"
cp -f "$FIX/manifest" "$TMP/manifest.keep"
sed 's/^abi .*/abi 99/' "$TMP/manifest.keep" > "$FIX/manifest"
SIRIUS_GLUE_ROOT=$FIX SIRIUS_GLUE_RUN_ROOT=$RUN sh "$GEN" "$OUT3" 2>/dev/null
check "ABI mismatch: exit 0 (output dir exists)" test -d "$OUT3"
check "ABI mismatch: nothing linked" test -z "$(find "$OUT3" -maxdepth 1 -type l -print -quit)"
cp -f "$TMP/manifest.keep" "$FIX/manifest"

# ---- 4. missing manifest: fail open ----------------------------------------
EMPTY=$TMP/empty-glue
mkdir -p "$EMPTY"
OUT4=$TMP/out4
mkdir -p "$OUT4"
SIRIUS_GLUE_ROOT=$EMPTY SIRIUS_GLUE_RUN_ROOT=$RUN sh "$GEN" "$OUT4" 2>/dev/null
check "missing manifest: exit 0 (output dir exists)" test -d "$OUT4"
check "missing manifest: nothing linked" test -z "$(find "$OUT4" -maxdepth 1 -type l -print -quit)"

# ---- 5. broken units.enable fails the build, not the boot ------------------
BROKEN=$TMP/broken-glue
cp -a "$DISTRO/glue/." "$BROKEN/"
printf 'no-such-unit.service multi-user.target\n' >> "$BROKEN/units.enable"
if bash "$GENMAN" "$BROKEN" "$TMP/broken.manifest" >/dev/null 2>&1; then
    bad "broken units.enable: manifest generator should have failed"
else
    ok
fi

# ---- 6. runtime configuration lifecycle and user overrides ----------------
cp "$FIX/manifest" "$TMP/runtime.manifest"
stale=$RUN/sysctl.d/60-sysrq.conf
sed '\|^run sysctl.d |d' "$TMP/runtime.manifest" > "$FIX/manifest"
setup_runtime
check "removed runtime record cleans up its old link" test ! -L "$stale"
cp "$TMP/runtime.manifest" "$FIX/manifest"
setup_runtime
rm "$stale"
printf 'kernel.sysrq=0\n' > "$stale"
setup_runtime
check "consumer-written runtime override preserved" grep -qx 'kernel.sysrq=0' "$stale"
sed '\|^run sysctl.d |d' "$TMP/runtime.manifest" > "$FIX/manifest"
setup_runtime
check "removing a record preserves consumer-written file" test -f "$stale"
cp "$TMP/runtime.manifest" "$FIX/manifest"

printf '[Match]\nOriginalName=wlan0\n\n[Link]\nMACAddress=02:57:55:08:5e:10\nMTUBytes=1400\n' > "$LEGACY"
setup_runtime
check "legacy file with user settings preserved" grep -qx 'MTUBytes=1400' "$LEGACY"
check "factory drop-in does not override user settings" test ! -e "$DROP"
printf '[Match]\nOriginalName=wlan0\n\n[Link]\nMACAddress=02:57:55:08:5e:20\n' > "$LEGACY"
setup_runtime
check "user MAC override preserved" grep -qx 'MACAddress=02:57:55:08:5e:20' "$LEGACY"
check "factory drop-in does not override user MAC" test ! -e "$DROP"
rm "$LEGACY"
ln -s /dev/null "$LEGACY"
setup_runtime
check "user .link mask preserved" test -L "$LEGACY"
check "factory drop-in does not override user mask" test ! -e "$DROP"
rm "$LEGACY"

# Invalid/missing factory data must remove a previous managed drop-in and
# leave the base .link in place. Test the actual multicast bit (second digit).
for value in 035755085e10 000000000000 025755085e1 invalid ''; do
    printf 'wlan0=%s\n' "$value" > "$PERSIST/wlan_mac.bin"
    setup_runtime
    check "invalid MAC '$value' uses fallback" test ! -e "$DROP"
    check "invalid MAC keeps base rule" test -L "$RUN/systemd/network/10-wlan0.link"
done
printf 'wlan0=A45046085E10\r\n' > "$PERSIST/wlan_mac.bin"
setup_runtime
check "valid unicast with odd first nibble and CRLF" grep -qx 'MACAddress=a4:50:46:08:5e:10' "$DROP"
rm "$PERSIST/wlan_mac.bin"
setup_runtime
check "missing factory data removes previous drop-in" test ! -e "$DROP"

# ---- 7. module-store drop-in must reach the versioned mount unit -----------
# The initrd bind-mounts /usr/lib/modules/<kver>, so the real unit is
# usr-lib-modules-<escaped kver>.mount and its name changes with every kernel.
# The store ships a prefix drop-in (usr-lib-modules-.mount.d/), which systemd
# applies to every mount unit under that path.  The generic dropin check above
# only proves the generator created the symlink, so verify systemd really
# consumes the directory: an unknown key placed in a probe drop-in is reported
# by systemd-analyze only when the directory is actually loaded for that unit.
if command -v systemd-analyze >/dev/null && command -v systemd-escape >/dev/null; then
    PREFIX_DIR=$OUT/usr-lib-modules-.mount.d
    if [ ! -d "$PREFIX_DIR" ]; then
        bad "module-store prefix drop-in directory missing from generator output"
    else
        check "module-store drop-in orders the mount before udevd" \
            grep -qx 'Before=systemd-udevd.service' "$PREFIX_DIR/20-sirius-udev.conf"
        for kver in 7.3.7-sdm670+ 6.1.0 5.10.0-rc1; do
            unit=$(systemd-escape -p "/usr/lib/modules/$kver").mount
            PROBE=$TMP/prefix-probe
            rm -rf "$PROBE"
            mkdir -p "$PROBE"
            cp -a "$PREFIX_DIR" "$PROBE/"
            printf '[Unit]\nDescription=module store probe\n\n[Mount]\nWhat=/dev/null\nWhere=/usr/lib/modules/%s\nType=none\nOptions=bind,ro\n' \
                "$kver" > "$PROBE/$unit"
            printf '[Unit]\nBogusKeyFromProbe=1\n' > "$PROBE/usr-lib-modules-.mount.d/90-probe.conf"
            # Control: a drop-in directory that is not a name prefix of the
            # unit must stay invisible, otherwise the probe proves nothing.
            mkdir -p "$PROBE/zzz.mount.d"
            printf '[Unit]\nBogusKeyFromControl=1\n' > "$PROBE/zzz.mount.d/90-control.conf"
            out=$(SYSTEMD_UNIT_PATH="$PROBE" systemd-analyze verify "$unit" 2>&1 || true)
            check "prefix drop-in applied to $unit" \
                grep -q 'BogusKeyFromProbe' <<<"$out"
            check "non-prefix drop-in ignored for $unit" \
                sh -c '! grep -q BogusKeyFromControl <<<"$1"' _ "$out"
        done
    fi
fi

# ---- 8. Exercise the camera part of sirius-test without probing host devices.
# The helper is a fixture. Never open the camera, even for --full.
mkdir -p "$TMP/isp/scripts"
sed -n '/^check_camera_isp() {$/,/^check_camera_isp$/p' "$FIX/scripts/sirius-test" > "$TMP/isp-check.sh"
cat > "$TMP/isp/scripts/sirius-isp" <<'EOF_HELPER'
#!/bin/sh
[ "$#" = 1 ] && [ "$1" = "$EXPECTED_MODE" ] || exit 2
echo "$REPORT"
exit "$ISP_RC"
EOF_HELPER
chmod 755 "$TMP/isp/scripts/sirius-isp"
isp_result() (
    GLUE=$TMP/isp
    FULL=$1
    export EXPECTED_MODE=$2 ISP_RC=$3 REPORT=$4
    pass() { echo PASS; }
    fail() { echo FAIL; }
    skip() { echo SKIP; }
    . "$TMP/isp-check.sh"
)
good='phase=complete result=0 opened=1 closed=1 frames=4 dma_frames=4'
check "fast ISP checks DMA-BUF" test "$(isp_result 0 dma 0 "$good")" = PASS
check "full ISP runs synthetic verification" test "$(isp_result 1 verify 0 "$good")" = PASS
check "busy ISP skips" test "$(isp_result 0 dma 75 '')" = SKIP
check "missing firmware fails" test "$(isp_result 1 verify 1 'missing firmware')" = FAIL
check "ISP timeout fails" test "$(isp_result 0 dma 124 '')" = FAIL
check "incomplete DMA fails" test "$(isp_result 0 dma 0 "${good%4}3")" = FAIL
check "unclosed ISP session fails" test "$(isp_result 1 verify 0 "${good/closed=1/closed=0}")" = FAIL
check "missing ISP report fails" test "$(isp_result 0 dma 0 '')" = FAIL

echo
echo "test-glue: $pass passed, $fail failed"
test "$fail" -eq 0
