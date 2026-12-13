#!/usr/bin/python3
"""Stage the Sirius WCN3990 NVM before hci_uart probes the controller."""

from pathlib import Path
import sys
from tempfile import NamedTemporaryFile


FALLBACK = bytes.fromhex("025755085e02")


def read_address(persist):
    if persist:
        path = Path(persist) / "wlan_bt/bt.mac"
        try:
            if not path.is_symlink() and path.stat().st_size == 6:
                addr = path.read_bytes()
                if len(addr) == 6 and addr not in (bytes(6), b"\xff" * 6):
                    return addr
        except OSError:
            pass
    print("Bluetooth: no valid factory address, using local fallback", file=sys.stderr)
    return FALLBACK


def publish(path, data):
    # A concurrent controller reset must see a complete file, mode 0600.
    f = NamedTemporaryFile(dir=path.parent, delete=False)
    tmp = Path(f.name)
    try:
        with f:
            f.write(data)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def stage(source, state, persist):
    addr = read_address(persist)
    publish(state / "bt.addr", addr.hex(":").upper().encode() + b"\n")
    # MIUI packs BT (type 2) and FM in one type 4 container. Only replace
    # the first BT tag (BD_ADDR, id 2), preserving all remaining radio data.
    data = bytearray(source.read_bytes())
    bt_size = int.from_bytes(data[5:8], "little")
    if (len(data) < 26 or data[0] != 4 or int.from_bytes(data[1:4], "little") != len(data) - 4
            or data[4] != 2 or not 18 <= bt_size <= len(data) - 8
            or data[8:12] != b"\x02\x00\x06\x00"):
        raise ValueError("unexpected WCN3990 NVM layout")
    data[20:26] = addr
    publish(state / "crnv21.bin", data)


if __name__ == "__main__":
    try:
        stage(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
    except (OSError, ValueError) as exc:
        sys.exit(f"Bluetooth: {exc}")
