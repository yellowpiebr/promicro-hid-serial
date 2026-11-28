"""Detecção e identificação da placa: modo HID, modo Serial (CDC) ou bootloader.

Fontes de informação (todas do próprio Windows):
  * coleções HID: API HID (winhid) - VID/PID, strings USB, Usage Page;
  * portas COM: registro (HARDWARE\\DEVICEMAP\\SERIALCOMM e Enum\\USB);
  * produto/série no modo Serial: PnP (Get-PnpDevice), só na consulta completa.

A consulta leve (``query=False``) não abre porta COM nem envia comandos, para
não atrapalhar outro programa conectado à placa.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from typing import Optional

import hidproto
import winhid
from usb_ids import (BOOTLOADERS, COMPATIBLE_VIDS, FIRMWARE_PIDS, FIRMWARE_VID, SKETCH_MHZ,
                     VENDOR_USAGE, VENDOR_USAGE_PAGE)

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if sys.platform == "win32" else 0
FIRMWARE_MHZ = 16          # suposta se o estado HID vier sem identidade USB


# =============================================================== processos auxiliares
def ps(script: str, timeout: float = 15) -> subprocess.CompletedProcess:
    """Roda um comando do PowerShell sem janela; nunca levanta exceção."""
    try:
        return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle",
                               "Hidden", "-Command", script], capture_output=True, text=True,
                              timeout=timeout, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(["powershell"], 1, "", str(exc))


# =============================================================== portas COM
def active_ports() -> set[str]:
    """Portas COM presentes agora (HKLM\\HARDWARE\\DEVICEMAP\\SERIALCOMM)."""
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
    """Gera (chave_dispositivo, vid, pid, instância, chave_instância) do registro."""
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
    """VID/PID USB da porta ``com`` (pelo registro Enum\\USB); None se não for USB."""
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
    """Interfaces (MI_xx) registradas para ``vid:pid``."""
    found = set()
    for dev, v, p, _inst, _dk in _usb_enum():
        if (v, p) == (vid, pid):
            m = re.search(r"&MI_([0-9A-F]{2})", dev, re.I)
            if m:
                found.add(f"MI_{m.group(1).upper()}")
    return sorted(found)


def is_board_port(ident) -> bool:
    """Porta de bootloader conhecido ou de placa com VID de Arduino/compatível."""
    return ident in BOOTLOADERS or bool(ident and ident[0] in COMPATIBLE_VIDS)


def cdc_firmware_ports() -> list[tuple[str, int, int]]:
    """Portas COM de firmware (não de bootloader) de placas compatíveis."""
    out = []
    for com in sorted(active_ports()):
        ident = port_identity(com)
        if ident and ident[0] in COMPATIBLE_VIDS and ident not in BOOTLOADERS:
            out.append((com, ident[0], ident[1]))
    return out


def cdc_touch_1200(com: str) -> tuple[bool, str]:
    """Abre e fecha a porta a 1200 bps: o core Arduino reinicia no bootloader."""
    r = ps(f"$p = New-Object System.IO.Ports.SerialPort '{com}',1200; "
           f"$p.Open(); Start-Sleep -Milliseconds 100; $p.Close()")
    if r.returncode != 0:
        err = (r.stderr.strip().splitlines() or ["erro desconhecido"])[-1]
        return False, err
    return True, ""


def cdc_query(com: str, lines: list[str], wait_ms: int = 1500) -> list[str]:
    """Abre a porta a 115200 com DTR, envia ``lines`` e devolve as linhas recebidas."""
    send = "; ".join(f"$p.WriteLine('{x}')" for x in lines)
    r = ps(f"$p = New-Object System.IO.Ports.SerialPort '{com}',115200; "
           f"$p.DtrEnable = $true; $p.RtsEnable = $true; $p.ReadTimeout = 200; "
           f"$p.NewLine = \"`n\"; $p.Open(); Start-Sleep -Milliseconds 400; {send}; "
           f"$end = (Get-Date).AddMilliseconds({wait_ms}); "
           f"while ((Get-Date) -lt $end) {{ try {{ $l = $p.ReadLine(); Write-Output $l.Trim() }} catch {{}} }}; "
           f"$p.Close()")
    return [x for x in r.stdout.splitlines() if x.strip()]


def pnp_usb_info(vid: int, pid: int) -> dict:
    """Produto e número de série reportados pelo dispositivo composto (PnP).

    O Windows não expõe o fabricante (iManufacturer) de portas COM pelo PnP.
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


# =============================================================== estado da placa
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
            names.append({(0x01, 0x06): "teclado HID", (0x01, 0x02): "mouse HID",
                          (VENDOR_USAGE_PAGE, VENDOR_USAGE): "canal de controle HID (0xFF00)"}
                         .get((i.usage_page, i.usage), f"HID {i.usage_page:04X}:{i.usage:02X}"))
        return {"kind": "hid", "path": v.path, "vidpid": (FIRMWARE_VID, pid),
                "version": ver or "HIDBridge 2.x", "mode": "HID",
                "manufacturer": v.manufacturer, "product": v.product, "serial": v.serial,
                "release": v.release, "interfaces": sorted(set(names)),
                "label": f"{ver or 'HIDBridge 2.x'} (USB HID, sem porta COM)"}
    return None


def _detect_raw(query: bool = True) -> dict:
    """O que a placa roda agora: {'kind': 'hid'|'cdc'|'bootloader'|None, ...}."""
    st = _hid_state(query)
    if st:
        return st
    for com in sorted(active_ports()):
        ident = port_identity(com)
        if ident in BOOTLOADERS:
            return {"kind": "bootloader", "port": com, "vidpid": ident, "mode": "Bootloader",
                    "interfaces": [f"porta {com} (bootloader)"],
                    "label": f"bootloader {BOOTLOADERS[ident][0]} em {com}"}
    ports = cdc_firmware_ports()
    if ports:
        com, vid, pid = ports[0]
        st = {"kind": "cdc", "port": com, "vidpid": (vid, pid), "mode": "HID + CDC",
              "interfaces": [f"{mi}" for mi in usb_interfaces(vid, pid)] or [f"porta {com}"],
              "manufacturer": "", "product": "", "serial": "", "version": "firmware com CDC"}
        if query:
            info = [x for x in cdc_query(com, ["0 INFO"]) if x.startswith("OK 0")]
            if info:
                st["version"] = info[0][5:]
            st.update(pnp_usb_info(vid, pid))
        st["label"] = f"{st['version']} (porta {com}, USB {vid:04X}:{pid:04X})"
        return st
    return {"kind": None, "mode": "", "label": "nenhuma placa reconhecida"}


def board_mhz(state: dict) -> Optional[int]:
    """Frequência da placa (16/8) deduzida do que ela mostra no USB; None = desconhecida."""
    kind = state.get("kind")
    if kind == "hid":
        return FIRMWARE_PIDS.get((state.get("vidpid") or (0, 0x0001))[1], FIRMWARE_MHZ)
    if kind == "bootloader":
        return BOOTLOADERS.get(state.get("vidpid"), (None, None))[1]
    if kind == "cdc":
        return SKETCH_MHZ.get(state.get("vidpid"))
    return None


def count_boards() -> int:
    """Quantas placas compatíveis estão conectadas (modo HID, Serial ou bootloader)."""
    n = 0
    for pid in FIRMWARE_PIDS:
        n += sum(1 for i in winhid.enumerate_interfaces(FIRMWARE_VID, pid)
                 if (i.usage_page, i.usage) == (VENDOR_USAGE_PAGE, VENDOR_USAGE))
    return n + sum(1 for com in active_ports() if is_board_port(port_identity(com)))


def detect_board(query: bool = True) -> dict:
    """Estado completo: ``_detect_raw`` + ``mhz`` (16/8/None) + ``count`` (placas)."""
    st = _detect_raw(query)
    st["mhz"] = board_mhz(st)
    st["count"] = count_boards()
    return st
