"""Board detection and identification: HID mode, Serial (CDC) mode or bootloader.

Sources of information (all from Windows itself):
  * HID collections: HID API (winhid) - VID/PID, USB strings, Usage Page;
  * COM ports: registry (HARDWARE\\DEVICEMAP\\SERIALCOMM and Enum\\USB);
  * product/serial number in Serial mode: PnP (Get-PnpDevice), full query only.

The light query (``query=False``) does not open the COM port or send commands,
so it does not disturb another program connected to the board.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from typing import Optional

import hidproto
import winhid
from i18n import t
from usb_ids import (BOOTLOADERS, COMPATIBLE_VIDS, FIRMWARE_PIDS, FIRMWARE_VID, SKETCH_MHZ,
                     VENDOR_USAGE, VENDOR_USAGE_PAGE)

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if sys.platform == "win32" else 0
FIRMWARE_MHZ = 16          # assumed if the HID state comes without a USB identity


# =============================================================== helper processes
# PowerShell writes in the console code page (cp850 on a Portuguese Windows: "ç" is 0x87),
# which Python would decode as UTF-8 and fail. The script asks for UTF-8 output instead,
# and any byte that still cannot be decoded is replaced instead of losing the output.
_PS_UTF8 = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; $OutputEncoding = [System.Text.Encoding]::UTF8; "


def ps(script: str, timeout: float = 15) -> subprocess.CompletedProcess:
    """Runs a PowerShell command without a window; never raises.

    ``stdout`` and ``stderr`` are always strings (possibly empty), decoded as UTF-8.
    """
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle",
                            "Hidden", "-Command", _PS_UTF8 + script], capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, creationflags=NO_WINDOW)
        return subprocess.CompletedProcess(r.args, r.returncode, r.stdout or "", r.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(["powershell"], 1, "", str(exc))


# =============================================================== COM ports
def active_ports() -> set[str]:
    """COM ports present right now (HKLM\\HARDWARE\\DEVICEMAP\\SERIALCOMM)."""
    import winreg
    out: set[str] = set()
    try:
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM")
    except OSError:
        return out
    with k:
        i = 0
        while True:
            try:
                out.add(str(winreg.EnumValue(k, i)[1]))
            except OSError:
                break
            i += 1
    return out


def _usb_enum():
    """Yields (device_key, vid, pid, instance, instance_key) from the registry."""
    import winreg
    try:
        usb = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Enum\USB")
    except OSError:
        return
    with usb:
        i = 0
        while True:
            try:
                dev = winreg.EnumKey(usb, i)
            except OSError:
                return
            i += 1
            m = re.match(r"VID_([0-9A-F]{4})&PID_([0-9A-F]{4})", dev, re.I)
            if not m:
                continue
            try:
                dk = winreg.OpenKey(usb, dev)
            except OSError:
                continue
            with dk:
                j = 0
                while True:
                    try:
                        inst = winreg.EnumKey(dk, j)
                    except OSError:
                        break
                    j += 1
                    yield dev, int(m.group(1), 16), int(m.group(2), 16), inst, dk


def port_identity(com: str) -> Optional[tuple[int, int]]:
    """USB VID/PID of port ``com`` (from the Enum\\USB registry); None if it is not USB."""
    import winreg
    for _dev, vid, pid, inst, dk in _usb_enum():
        try:
            with winreg.OpenKey(dk, inst + r"\Device Parameters") as pk:
                name = winreg.QueryValueEx(pk, "PortName")[0]
        except OSError:
            continue
        if str(name).upper() == com.upper():
            return vid, pid
    return None


def usb_interfaces(vid: int, pid: int) -> list[str]:
    """Interfaces (MI_xx) registered for ``vid:pid``."""
    found = set()
    for dev, v, p, _inst, _dk in _usb_enum():
        if (v, p) == (vid, pid):
            m = re.search(r"&MI_([0-9A-F]{2})", dev, re.I)
            if m:
                found.add(f"MI_{m.group(1).upper()}")
    return sorted(found)


def is_board_port(ident) -> bool:
    """Port of a known bootloader or of a board with an Arduino/compatible VID."""
    return ident in BOOTLOADERS or bool(ident and ident[0] in COMPATIBLE_VIDS)


def cdc_firmware_ports() -> list[tuple[str, int, int]]:
    """Firmware (not bootloader) COM ports of compatible boards."""
    out = []
    for com in sorted(active_ports()):
        ident = port_identity(com)
        if ident and ident[0] in COMPATIBLE_VIDS and ident not in BOOTLOADERS:
            out.append((com, ident[0], ident[1]))
    return out


def cdc_touch_1200(com: str) -> tuple[bool, str]:
    """Opens and closes the port at 1200 baud: the Arduino core restarts into the bootloader."""
    # 'Stop': a failed Open (port in use) ends the script with an error; without it
    # PowerShell would carry on and exit with code 0, as if the touch had worked
    r = ps(f"$ErrorActionPreference = 'Stop'; $p = New-Object System.IO.Ports.SerialPort '{com}',1200; "
           f"$p.Open(); Start-Sleep -Milliseconds 100; $p.Close()")
    if r.returncode != 0 or r.stderr.strip():
        lines = [ln.strip() for ln in r.stderr.splitlines() if ln.strip()]
        return False, lines[0] if lines else t("unknown_error")
    return True, ""


def cdc_query(com: str, lines: list[str], wait_ms: int = 1500) -> list[str]:
    """Opens the port at 115200 with DTR, sends ``lines`` and returns the lines received."""
    send = "; ".join(f"$p.WriteLine('{x}')" for x in lines)
    r = ps(f"$p = New-Object System.IO.Ports.SerialPort '{com}',115200; "
           f"$p.DtrEnable = $true; $p.RtsEnable = $true; $p.ReadTimeout = 200; "
           f"$p.NewLine = \"`n\"; $p.Open(); Start-Sleep -Milliseconds 400; {send}; "
           f"$end = (Get-Date).AddMilliseconds({wait_ms}); "
           f"while ((Get-Date) -lt $end) {{ try {{ $l = $p.ReadLine(); Write-Output $l.Trim() }} catch {{}} }}; "
           f"$p.Close()")
    return [x for x in r.stdout.splitlines() if x.strip()]


def pnp_usb_info(vid: int, pid: int) -> dict:
    """Product and serial number reported by the composite device (PnP).

    Windows does not expose the manufacturer (iManufacturer) of COM ports through PnP.
    """
    r = ps("Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | "
           f"Where-Object {{ $_.InstanceId -like 'USB\\VID_{vid:04X}&PID_{pid:04X}\\*' }} | "
           "Select-Object -First 1 | ForEach-Object { [pscustomobject]@{ id = $_.InstanceId; "
           "prod = (Get-PnpDeviceProperty -InstanceId $_.InstanceId "
           "-KeyName DEVPKEY_Device_BusReportedDeviceDesc).Data } } | ConvertTo-Json")
    try:
        d = json.loads(r.stdout) if r.stdout.strip() else {}
    except ValueError:
        d = {}
    serial = str(d.get("id", "")).split("\\")[-1] if d else ""
    return {"product": d.get("prod") or "", "serial": "" if "&" in serial else serial}


# =============================================================== board state
def _hid_state(query: bool) -> Optional[dict]:
    for pid, mhz in FIRMWARE_PIDS.items():
        ifaces = winhid.enumerate_interfaces(FIRMWARE_VID, pid)
        vendor = [i for i in ifaces if (i.usage_page, i.usage) == (VENDOR_USAGE_PAGE, VENDOR_USAGE)]
        if not vendor:
            continue
        v = vendor[0]
        ver = hidproto.try_command(v.path, hidproto.CMD_VERSION) if query else None
        names = []
        for i in ifaces:
            names.append({(0x01, 0x06): t("if_keyboard"), (0x01, 0x02): t("if_mouse"),
                          (VENDOR_USAGE_PAGE, VENDOR_USAGE): t("if_control")}
                         .get((i.usage_page, i.usage), f"HID {i.usage_page:04X}:{i.usage:02X}"))
        return {"kind": "hid", "path": v.path, "vidpid": (FIRMWARE_VID, pid),
                "version": ver or "HIDBridge 2.x", "mode": "HID",
                "manufacturer": v.manufacturer, "product": v.product, "serial": v.serial,
                "release": v.release, "interfaces": sorted(set(names)),
                "label": t("label_hid", version=ver or "HIDBridge 2.x")}
    return None


# What was found about the board in Serial mode, per (port, VID, PID): version (needs the
# COM port, so only in a full query), product and serial number (from Windows' PnP, no COM
# port needed). Kept so the light periodic query does not wipe them; cleared when no board
# in Serial mode is connected.
_cdc_info: dict[tuple, dict] = {}


def _detect_raw(query: bool = True) -> dict:
    """What the board is running now: {'kind': 'hid'|'cdc'|'bootloader'|None, ...}."""
    st = _hid_state(query)
    if st:
        return st
    for com in sorted(active_ports()):
        ident = port_identity(com)
        if ident in BOOTLOADERS:
            return {"kind": "bootloader", "port": com, "vidpid": ident, "mode": "Bootloader",
                    "interfaces": [t("if_bootloader_port", port=com)],
                    "label": t("label_bootloader", desc=BOOTLOADERS[ident][0], port=com)}
    ports = cdc_firmware_ports()
    if ports:
        com, vid, pid = ports[0]
        st = {"kind": "cdc", "port": com, "vidpid": (vid, pid), "mode": "HID + CDC",
              "interfaces": [f"{mi}" for mi in usb_interfaces(vid, pid)] or [t("if_port", port=com)],
              "manufacturer": "", "product": "", "serial": "", "version": t("firmware_with_cdc")}
        known = _cdc_info.setdefault((com, vid, pid), {})
        if query:
            info = [x for x in cdc_query(com, ["0 INFO"]) if x.startswith("OK 0")]
            if info:
                known["version"] = info[0][5:]
        if query or "product" not in known:
            known.update(pnp_usb_info(vid, pid))         # PnP only: does not open the COM port
        st.update({k: v for k, v in known.items() if v})
        st["label"] = t("label_cdc", version=st["version"], port=com, usb=f"{vid:04X}:{pid:04X}")
        return st
    _cdc_info.clear()
    return {"kind": None, "mode": "", "label": t("no_board")}


def board_mhz(state: dict) -> Optional[int]:
    """Board clock (16/8) deduced from what it shows on USB; None = unknown."""
    kind = state.get("kind")
    if kind == "hid":
        return FIRMWARE_PIDS.get((state.get("vidpid") or (0, 0x0001))[1], FIRMWARE_MHZ)
    if kind == "bootloader":
        return BOOTLOADERS.get(state.get("vidpid"), (None, None))[1]
    if kind == "cdc":
        return SKETCH_MHZ.get(state.get("vidpid"))
    return None


def count_boards() -> int:
    """How many compatible boards are connected (HID mode, Serial mode or bootloader)."""
    n = 0
    for pid in FIRMWARE_PIDS:
        n += sum(1 for i in winhid.enumerate_interfaces(FIRMWARE_VID, pid)
                 if (i.usage_page, i.usage) == (VENDOR_USAGE_PAGE, VENDOR_USAGE))
    return n + sum(1 for com in active_ports() if is_board_port(port_identity(com)))


def detect_board(query: bool = True) -> dict:
    """Full state: ``_detect_raw`` + ``mhz`` (16/8/None) + ``count`` (boards)."""
    st = _detect_raw(query)
    st["mhz"] = board_mhz(st)
    st["count"] = count_boards()
    return st
