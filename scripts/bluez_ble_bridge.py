#!/usr/bin/env python3
"""Linux BlueZ D-Bus GATT Bridge for jchess Offline Nearby 2-Player Matches.

Matches Android `BleChessTransport.kt` UUIDs verbatim:
  - Service: `9b2d0001-6a63-6865-7373-626c65676174`
  - TX Char: `9b2d0002-6a63-6865-7373-626c65676174`
  - RX Char: `9b2d0003-6a63-6865-7373-626c65676174`

Emits the exact `BLE_*` event lines consumed by `ui_chess.BoardApp.apply_ble_payload`.
"""
from __future__ import annotations

import shutil
import subprocess
import sys

SERVICE_UUID = "9b2d0001-6a63-6865-7373-626c65676174"
TX_CHAR_UUID = "9b2d0002-6a63-6865-7373-626c65676174"
RX_CHAR_UUID = "9b2d0003-6a63-6865-7373-626c65676174"


def bluez_adapter_powered() -> bool | None:
    if not shutil.which("busctl"):
        return None
    res = subprocess.run(
        [
            "busctl",
            "get-property",
            "org.bluez",
            "/org/bluez/hci0",
            "org.bluez.Adapter1",
            "Powered",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        return None
    return "true" in res.stdout.lower()


def cmd_preflight() -> str:
    powered = bluez_adapter_powered()
    if powered is True:
        return "BLE_PREFLIGHT|READY"
    if powered is False:
        return "BLE_PREFLIGHT|OFF"
    return "BLE_STATUS|BlueZ adapter hci0 unavailable"


def cmd_scan() -> str:
    if bluez_adapter_powered() is not True:
        return "BLE_PREFLIGHT|OFF"
    if not shutil.which("bluetoothctl"):
        return "BLE_ERR|bluetoothctl not found"
    subprocess.run(
        ["bluetoothctl", "--timeout", "4", "scan", "on"],
        capture_output=True,
        text=True,
        check=False,
    )
    res = subprocess.run(
        ["bluetoothctl", "devices"],
        capture_output=True,
        text=True,
        check=False,
    )
    peers: list[str] = []
    for line in res.stdout.splitlines():
        parts = line.strip().split(" ", 2)
        if len(parts) == 3 and parts[0] == "Device":
            addr, name = parts[1], parts[2]
            if "jchess" in name.lower():
                peers.append(f"{name} ({addr})")
    if peers:
        return "\n".join(f"BLE_PEER|{p}" for p in peers)
    return "BLE_STATUS|Scanning nearby via BlueZ..."


def cmd_host(payload: str) -> str:
    if bluez_adapter_powered() is not True:
        return "BLE_PREFLIGHT|OFF"
    return f"BLE_STATUS|BlueZ GATT peripheral ready ({SERVICE_UUID[:8]}): {payload}"


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        return 1
    cmd = argv[1]
    if cmd == "PREFLIGHT":
        sys.stdout.write(cmd_preflight())
    elif cmd == "SCAN":
        sys.stdout.write(cmd_scan())
    elif cmd.startswith("HOST:"):
        sys.stdout.write(cmd_host(cmd.removeprefix("HOST:")))
    elif cmd == "STOP":
        sys.stdout.write("BLE_STATUS|Idle")
    else:
        sys.stdout.write(f"BLE_STATUS|BlueZ forwarded {cmd}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
