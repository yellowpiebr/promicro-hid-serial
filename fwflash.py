"""Pro Micro HID Serial - núcleo comum de gravação do Pro Micro (ATmega32U4).

Só biblioteca padrão do Python + DLLs do Windows (setupapi, hid, kernel32) e o
avrdude do pacote "Arduino AVR Boards". Sem pyserial, sem hidapi.

Fluxo de uma gravação (``flash``):
  1. detecta o que a placa roda agora:
       - firmware HIDBridge 2.x (USB HID, sem CDC)  -> comando BOOT pelo HID
       - firmware com porta COM (CDC)               -> toque de 1200 bps
       - nada reconhecido                           -> pede reset duplo (RST-GND)
  2. espera a porta COM do bootloader Caterina (~8 s de janela);
  3. confere a identidade do bootloader (Leonardo/SparkFun, 16 ou 8 MHz);
  4. numa ÚNICA sessão do avrdude: lê a flash atual para backups/ e grava o
     novo firmware (se a leitura falhar, nada é gravado), com verificação;
  5. espera a placa voltar e mostra o que ela é agora (HID ou COM).

A área do bootloader (a partir de 0x7000) nunca é gravada: o arquivo é
recortado antes, e o bootloader e os fusíveis ficam intactos.
"""
from __future__ import annotations

import ctypes
import datetime as _dt
import glob
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes as W
from pathlib import Path
from typing import Optional

BASE = Path(__file__).resolve().parent
# Empacotado num .exe único (PyInstaller): firmwares e avrdude vêm de dentro dele.
RES = Path(getattr(sys, "_MEIPASS", BASE))
FIRMWARE_DIR = RES / "firmware"
BACKUP_DIR = BASE / "backups"
BUNDLED_AVRDUDE = RES / "avrdude" / "avrdude.exe"
BUNDLED_AVRDUDE_CONF = RES / "avrdude" / "avrdude.conf"

HID_VID, HID_PID = 0x1209, 0x0001      # firmware HIDBridge 2.x (UsbIdentity.h)
HID_PIDS = {0x0001: 16, 0x0002: 8}     # PID -> frequência (versão 16 MHz / 8 MHz 3,3 V)
BOOT_START = 0x7000                    # Caterina de 4 KB: 0x7000..0x7FFF
CDC_VIDS = {0x1209, 0x2341, 0x2A03, 0x1B4F, 0x239A}

# bootloaders Caterina conhecidos: (VID, PID) -> (descrição, MHz)
BOOTLOADERS = {
    (0x2341, 0x0036): ("Arduino Leonardo (Caterina)", 16),
    (0x2A03, 0x0036): ("Arduino Leonardo (Caterina)", 16),
    (0x2341, 0x0037): ("Arduino Micro (Caterina)", 16),
    (0x1B4F, 0x9205): ("SparkFun Pro Micro 5V (Caterina)", 16),
    (0x1B4F, 0x9203): ("SparkFun Pro Micro 3,3V (Caterina)", 8),
}

# Frequência indicada pela identidade USB do firmware (sketch) em execução.
# Os firmwares deste programa (1209:0001) são de 16 MHz: se funcionam no USB,
# o cristal é de 16 MHz.
SKETCH_MHZ = {
    (0x1209, 0x0001): 16,          # HIDBridge 1.1.0 (CDC) / 2.0 (HID), 16 MHz
    (0x1209, 0x0002): 8,           # HIDBridge 1.0.1 (CDC) / 2.0 (HID), 8 MHz (3,3 V)
    (0x2341, 0x8036): 16, (0x2A03, 0x8036): 16,   # Arduino Leonardo
    (0x2341, 0x8037): 16, (0x2A03, 0x8037): 16,   # Arduino Micro
    (0x1B4F, 0x9206): 16,          # SparkFun Pro Micro 5V
    (0x1B4F, 0x9204): 8,           # SparkFun Pro Micro 3,3V
}
FIRMWARE_MHZ = 16                  # frequência dos firmwares embutidos


def say(msg: str = "") -> None:
    """Mensagem técnica (linha de comando). A interface não a mostra."""
    print(msg, flush=True)


def step(msg: str) -> None:
    """Passo em linguagem simples, mostrado pela interface. Na linha de comando: nada."""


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


def port_identity(com: str) -> Optional[tuple[int, int]]:
    """VID/PID USB da porta ``com`` (pelo registro Enum\\USB)."""
    import winreg
    root = r"SYSTEM\CurrentControlSet\Enum\USB"
    try:
        usb = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root)
    except OSError:
        return None
    with usb:
        i = 0
        while True:
            try:
                dev = winreg.EnumKey(usb, i)
            except OSError:
                return None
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
                    try:
                        pk = winreg.OpenKey(dk, inst + r"\Device Parameters")
                        with pk:
                            name = winreg.QueryValueEx(pk, "PortName")[0]
                    except OSError:
                        continue
                    if str(name).upper() == com.upper():
                        return int(m.group(1), 16), int(m.group(2), 16)


# Processos auxiliares (PowerShell, avrdude) sem abrir janela de console.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if sys.platform == "win32" else 0


def _ps(script: str, timeout: float = 15) -> subprocess.CompletedProcess:
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
                           "-Command", script],
                          capture_output=True, text=True, timeout=timeout,
                          creationflags=NO_WINDOW)


def cdc_touch_1200(com: str) -> bool:
    """Abre e fecha a porta a 1200 bps: o core Arduino reinicia no bootloader."""
    r = _ps(f"$p = New-Object System.IO.Ports.SerialPort '{com}',1200; "
            f"$p.Open(); Start-Sleep -Milliseconds 100; $p.Close()")
    if r.returncode != 0:
        say(f"   não foi possível abrir {com}: {r.stderr.strip().splitlines()[-1:]}")
        say("   (feche qualquer programa que esteja usando a porta: app, Monitor Serial...)")
        return False
    return True


def cdc_query(com: str, lines: list[str], wait_ms: int = 1500) -> list[str]:
    """Abre a porta a 115200 com DTR, envia ``lines`` e devolve o que chegar."""
    send = "; ".join(f"$p.WriteLine('{x}')" for x in lines)
    r = _ps(f"$p = New-Object System.IO.Ports.SerialPort '{com}',115200; "
            f"$p.DtrEnable = $true; $p.RtsEnable = $true; $p.ReadTimeout = 200; "
            f"$p.NewLine = \"`n\"; $p.Open(); Start-Sleep -Milliseconds 400; {send}; "
            f"$end = (Get-Date).AddMilliseconds({wait_ms}); "
            f"while ((Get-Date) -lt $end) {{ try {{ $l = $p.ReadLine(); Write-Output $l.Trim() }} catch {{}} }}; "
            f"$p.Close()")
    return [x for x in r.stdout.splitlines() if x.strip()]


def cdc_firmware_ports() -> list[tuple[str, int, int]]:
    """Portas COM de firmware (não de bootloader) de placas conhecidas."""
    out = []
    for com in sorted(active_ports()):
        ident = port_identity(com)
        if ident and ident[0] in CDC_VIDS and ident not in BOOTLOADERS:
            out.append((com, ident[0], ident[1]))
    return out


# =============================================================== HID (firmware 2.x)
class _GUID(ctypes.Structure):
    _fields_ = [("Data1", W.DWORD), ("Data2", W.WORD), ("Data3", W.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


class _IFDATA(ctypes.Structure):
    _fields_ = [("cbSize", W.DWORD), ("Guid", _GUID), ("Flags", W.DWORD),
                ("Reserved", ctypes.c_size_t)]


class _ATTR(ctypes.Structure):
    _fields_ = [("Size", W.ULONG), ("VendorID", W.USHORT), ("ProductID", W.USHORT),
                ("VersionNumber", W.USHORT)]


class _CAPS(ctypes.Structure):
    _fields_ = [("Usage", W.USHORT), ("UsagePage", W.USHORT), ("InLen", W.USHORT),
                ("OutLen", W.USHORT), ("FeatLen", W.USHORT), ("Rest", W.USHORT * 27)]


_api_cache = None


def _api():
    global _api_cache
    if _api_cache:
        return _api_cache
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    sa = ctypes.WinDLL("setupapi", use_last_error=True)
    hid = ctypes.WinDLL("hid", use_last_error=True)
    H, V = W.HANDLE, ctypes.c_void_p
    k32.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, V, W.DWORD, W.DWORD, H]
    k32.CreateFileW.restype = H
    k32.CloseHandle.argtypes = [H]
    sa.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(_GUID), W.LPCWSTR, W.HWND, W.DWORD]
    sa.SetupDiGetClassDevsW.restype = H
    sa.SetupDiEnumDeviceInterfaces.argtypes = [H, V, ctypes.POINTER(_GUID), W.DWORD,
                                               ctypes.POINTER(_IFDATA)]
    sa.SetupDiGetDeviceInterfaceDetailW.argtypes = [H, ctypes.POINTER(_IFDATA), V, W.DWORD,
                                                    ctypes.POINTER(W.DWORD), V]
    sa.SetupDiDestroyDeviceInfoList.argtypes = [H]
    hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(_GUID)]
    hid.HidD_GetAttributes.argtypes = [H, ctypes.POINTER(_ATTR)]
    hid.HidD_GetPreparsedData.argtypes = [H, ctypes.POINTER(V)]
    hid.HidD_FreePreparsedData.argtypes = [V]
    hid.HidP_GetCaps.argtypes = [V, ctypes.POINTER(_CAPS)]
    hid.HidD_SetFeature.argtypes = [H, V, W.ULONG]
    hid.HidD_GetFeature.argtypes = [H, V, W.ULONG]
    _api_cache = (k32, sa, hid)
    return _api_cache


_INVALID = ctypes.c_void_p(-1).value


def _hid_open(path: str, access: int):
    k32, _, _ = _api()
    h = k32.CreateFileW(path, access, 3, None, 3, 0, None)
    return None if h in (None, 0, _INVALID) else h


def hid_control_paths(vid: int = HID_VID, pid: int = HID_PID) -> list[str]:
    """Caminhos da coleção vendor 0xFF00 do firmware HIDBridge 2.x."""
    if sys.platform != "win32":
        return []
    k32, sa, hid = _api()
    g = _GUID()
    hid.HidD_GetHidGuid(ctypes.byref(g))
    hdev = sa.SetupDiGetClassDevsW(ctypes.byref(g), None, None, 0x12)
    out, i = [], 0
    try:
        while True:
            d = _IFDATA()
            d.cbSize = ctypes.sizeof(d)
            if not sa.SetupDiEnumDeviceInterfaces(hdev, None, ctypes.byref(g), i, ctypes.byref(d)):
                break
            i += 1
            need = W.DWORD()
            sa.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(d), None, 0, ctypes.byref(need), None)
            if not need.value:
                continue
            buf = ctypes.create_string_buffer(need.value)
            ctypes.cast(buf, ctypes.POINTER(W.DWORD))[0] = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
            if not sa.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(d), buf, need, None, None):
                continue
            path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
            if f"vid_{vid:04x}&pid_{pid:04x}" not in path.lower():
                continue
            h = _hid_open(path, 0)
            if h is None:
                continue
            try:
                pp = ctypes.c_void_p()
                if not hid.HidD_GetPreparsedData(h, ctypes.byref(pp)):
                    continue
                c = _CAPS()
                hid.HidP_GetCaps(pp, ctypes.byref(c))
                hid.HidD_FreePreparsedData(pp)
                if c.UsagePage == 0xFF00 and c.Usage == 0x01:
                    out.append(path)
            finally:
                k32.CloseHandle(h)
    finally:
        sa.SetupDiDestroyDeviceInfoList(hdev)
    return out


def _crc8(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def hid_command(path: str, cmd: int, data: bytes = b"", timeout: float = 2.0) -> Optional[str]:
    """Envia um comando do protocolo HIDBridge v2 e devolve o texto do OK."""
    k32, _, hid = _api()
    h = _hid_open(path, 0xC0000000)
    if h is None:
        return None
    try:
        seq = int.from_bytes(os.urandom(2), "little") or 1
        r = bytearray(64)
        r[0:8] = bytes([1, 2, cmd, 0]) + struct.pack("<H", seq) + bytes([0, len(data)])
        r[8:8 + len(data)] = data
        r[63] = _crc8(bytes(r[1:63]))
        if not hid.HidD_SetFeature(h, ctypes.create_string_buffer(bytes(r), 64), 64):
            return None
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            b = ctypes.create_string_buffer(64)
            b[0] = 1
            if not hid.HidD_GetFeature(h, b, 64):
                return None
            raw = b.raw
            if _crc8(raw[1:63]) == raw[63] and struct.unpack_from("<H", raw, 4)[0] == seq:
                st = raw[6]
                if st == 0x03:
                    return raw[8:8 + min(raw[7], 55)].decode("ascii", "replace")
                if st >= 0x10:
                    return None
            time.sleep(0.002)
        return None
    finally:
        k32.CloseHandle(h)


# =============================================================== estado da placa
def _detect_raw(query: bool = True) -> dict:
    """O que a placa roda agora: {'kind': 'hid'|'cdc'|'bootloader'|None, ...}.

    Args:
        query: se False, não envia nada à placa por CDC (não abre a porta COM);
            serve para consultas periódicas sem atrapalhar outro programa.
    """
    for pid in HID_PIDS:
        for path in hid_control_paths(HID_VID, pid):
            ver = hid_command(path, 0x04) if query else "HIDBridge 2.x"
            if ver:
                return {"kind": "hid", "path": path, "version": ver, "vidpid": (HID_VID, pid),
                        "label": f"{ver} (USB HID, sem porta COM)"}
    for com in sorted(active_ports()):
        ident = port_identity(com)
        if ident in BOOTLOADERS:
            return {"kind": "bootloader", "port": com, "vidpid": ident,
                    "label": f"bootloader {BOOTLOADERS[ident][0]} em {com}"}
    ports = cdc_firmware_ports()
    if ports:
        com, vid, pid = ports[0]
        info = [x for x in cdc_query(com, ["0 INFO"]) if x.startswith("OK 0")] if query else []
        name = info[0][5:] if info else "firmware com CDC"
        return {"kind": "cdc", "port": com, "vidpid": (vid, pid), "version": name,
                "label": f"{name} (porta {com}, USB {vid:04X}:{pid:04X})"}
    return {"kind": None, "label": "nenhuma placa reconhecida"}


def board_mhz(state: dict) -> Optional[int]:
    """Frequência da placa (16/8) deduzida do que ela mostra no USB; None = desconhecida."""
    kind = state.get("kind")
    if kind == "hid":
        return HID_PIDS.get((state.get("vidpid") or (0, HID_PID))[1], FIRMWARE_MHZ)
    if kind == "bootloader":
        return BOOTLOADERS.get(state.get("vidpid"), (None, None))[1]
    if kind == "cdc":
        return SKETCH_MHZ.get(state.get("vidpid"))
    return None


def detect_board(query: bool = True) -> dict:
    """Como ``_detect_raw`` e também ``state['mhz']`` (16, 8 ou None)."""
    st = _detect_raw(query)
    st["mhz"] = board_mhz(st)
    return st


def mhz_block_message(mhz: int) -> str:
    return (f"Esta placa é de {mhz} MHz e não há versão do programa para essa frequência; "
            "gravar outra deixaria o USB da placa sem funcionar. Gravação proibida: nada foi "
            "alterado.")


def safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9.\-]+", "_", text).strip("_")[:40] or "desconhecido"


# =============================================================== Intel HEX
def read_hex(path: Path) -> dict[int, int]:
    mem: dict[int, int] = {}
    base = 0
    for n, line in enumerate(path.read_text().splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if not line.startswith(":"):
            raise ValueError(f"{path.name}:{n}: linha HEX inválida")
        b = bytes.fromhex(line[1:])
        if (sum(b) & 0xFF) != 0:
            raise ValueError(f"{path.name}:{n}: checksum HEX inválido")
        ln, addr, typ = b[0], (b[1] << 8) | b[2], b[3]
        data = b[4:4 + ln]
        if typ == 0x00:
            for i, v in enumerate(data):
                mem[base + addr + i] = v
        elif typ == 0x01:
            break
        elif typ == 0x02:
            base = ((data[0] << 8) | data[1]) << 4
        elif typ == 0x04:
            base = ((data[0] << 8) | data[1]) << 16
    return mem


def write_hex(mem: dict[int, int], path: Path) -> None:
    lines = []
    addrs = sorted(mem)
    i = 0
    while i < len(addrs):
        start = addrs[i]
        chunk = [mem[start]]
        while (i + len(chunk) < len(addrs) and len(chunk) < 16
               and addrs[i + len(chunk)] == start + len(chunk)
               and (start + len(chunk)) % 16 != 0):
            chunk.append(mem[addrs[i + len(chunk)]])
        rec = bytes([len(chunk), (start >> 8) & 0xFF, start & 0xFF, 0]) + bytes(chunk)
        lines.append(":" + (rec + bytes([(-sum(rec)) & 0xFF])).hex().upper())
        i += len(chunk)
    lines.append(":00000001FF")
    path.write_text("\n".join(lines) + "\n")


def app_region_hex(src: Path, boot_start: int = BOOT_START) -> tuple[Path, int]:
    """Cópia temporária só com a área do aplicativo (< ``boot_start``)."""
    mem = read_hex(src)
    app = {a: v for a, v in mem.items() if a < boot_start}
    if not app:
        raise ValueError(f"{src.name} não tem dados na área do aplicativo")
    used = max(a for a, v in app.items() if v != 0xFF) + 1 if any(v != 0xFF for v in app.values()) else 0
    tmp = Path(tempfile.gettempdir()) / f"promicro_{os.getpid()}_{src.stem}.hex"
    write_hex(app, tmp)
    return tmp, used


# =============================================================== avrdude
def find_avrdude() -> tuple[str, str]:
    if BUNDLED_AVRDUDE.exists() and BUNDLED_AVRDUDE_CONF.exists():
        return str(BUNDLED_AVRDUDE), str(BUNDLED_AVRDUDE_CONF)
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "Arduino15" / "packages" / "arduino" / "tools" / "avrdude"
    for exe in sorted(glob.glob(str(base / "*" / "bin" / "avrdude.exe")), reverse=True):
        conf = Path(exe).parents[1] / "etc" / "avrdude.conf"
        if conf.exists():
            return exe, str(conf)
    raise SystemExit("avrdude não encontrado. Instale 'Arduino AVR Boards' no Arduino IDE "
                     "(Ferramentas > Placa > Gerenciador de placas).")


# =============================================================== gravação
def enter_bootloader(state: dict, method: str = "auto") -> bool:
    """Coloca a placa no bootloader. Retorna False se foi pedido o reset manual."""
    if state["kind"] == "bootloader":
        return True
    if method in ("auto", "hid") and state["kind"] == "hid":
        say("-> comando BOOT pelo USB HID")
        if hid_command(state["path"], 0x7E, b"BOOT") is not None:
            return True
        say("   o firmware não aceitou o BOOT")
    if method in ("auto", "cdc") and state["kind"] == "cdc":
        say(f"-> toque de 1200 bps em {state['port']}")
        if cdc_touch_1200(state["port"]):
            return True
    say("\n>>> Dê DOIS toques rápidos de RST no GND do Pro Micro AGORA "
        "(Leonardo/Micro: aperte reset duas vezes).")
    step("Encoste o pino RST no GND duas vezes, rapidamente.")
    return False


def wait_bootloader(before: set[str], timeout: float = 15) -> Optional[str]:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        for com in sorted(active_ports() - before):
            if port_identity(com) in BOOTLOADERS or port_identity(com) is None:
                return com
        for com in sorted(active_ports()):
            if port_identity(com) in BOOTLOADERS:
                return com
        time.sleep(0.1)
    return None


def wait_board(timeout: float = 15) -> dict:
    end = time.monotonic() + timeout
    st = {"kind": None, "label": "nenhuma placa reconhecida"}
    while time.monotonic() < end:
        time.sleep(0.7)
        if any(port_identity(c) in BOOTLOADERS for c in active_ports()):
            continue
        st = detect_board()
        if st["kind"] in ("hid", "cdc"):
            return st
    return st


def _mhz_step(mhz: int) -> None:
    step("Placa de 3,3 V (8 MHz) identificada: será gravada a versão de 8 MHz." if mhz == 8
         else "Placa de 5 V (16 MHz) identificada.")


def flash(hexfile, *, yes: bool = False, method: str = "auto", dry_run: bool = False,
          expect: Optional[str] = None, mhz: int = 16, backup: bool = True) -> int:
    """Grava um firmware (com ``backup``, salva antes a flash atual). 0 = tudo certo.

    ``hexfile`` pode ser um arquivo (de ``mhz`` MHz) ou um dicionário
    ``{16: arquivo, 8: arquivo}``: a versão é escolhida pela frequência da placa,
    identificada antes (pela identidade USB) e confirmada pelo bootloader. Se a
    frequência não tiver versão, ou não puder ser confirmada, nada é gravado.
    """
    files = ({int(k): Path(v) for k, v in hexfile.items()} if isinstance(hexfile, dict)
             else {mhz: Path(hexfile)})
    for p in files.values():
        if not p.exists():
            say(f"Arquivo não encontrado: {p}")
            step("Arquivo do programa não encontrado.")
            return 2
    if backup:
        BACKUP_DIR.mkdir(exist_ok=True)
    avrdude, conf = find_avrdude()

    step("Procurando o Arduino...")
    say("== Placa agora ==")
    state = detect_board()
    say(f"   {state['label']}  [frequência: {state.get('mhz') or 'desconhecida'}]")
    step("Arduino encontrado." if state["kind"] else
         "Arduino não reconhecido. Será preciso fazer o reset manual.")
    # Frequência ANTES de mexer na placa (nem reinicia no bootloader).
    sel = state.get("mhz")
    if sel is not None:
        if sel not in files:
            say(f"!!! Placa de {sel} MHz e não há versão de {sel} MHz: gravação proibida.")
            step(mhz_block_message(sel))
            return 4
        _mhz_step(sel)
    names = ", ".join(f"{k} MHz: {v.name}" for k, v in sorted(files.items()))
    say(f"== Vai gravar ==\n   {files[sel].name if sel else names}  (área do bootloader preservada)")
    if dry_run:
        how = {"hid": "comando BOOT pelo HID", "cdc": f"toque de 1200 bps em {state.get('port')}",
               "bootloader": "já está no bootloader"}.get(state["kind"], "reset duplo manual")
        say(f"== Simulação ==\n   entraria no bootloader por: {how}\n   nada foi alterado.")
        if sel is None:
            step("A frequência da placa será confirmada durante a gravação.")
        step("Simulação concluída. Nada foi alterado.")
        return 0
    if not yes:
        r = input("\nFazer backup do firmware atual e gravar? [s/N] ").strip().lower()
        if r not in ("s", "sim", "y", "yes"):
            say("Cancelado.")
            return 1

    before = active_ports()
    step("Preparando o Arduino para a gravação...")
    enter_bootloader(state, method)
    say("   aguardando o bootloader (até 15 s)...")
    port = wait_bootloader(before)
    if not port:
        say("O bootloader não apareceu. Rode de novo e faça o reset duplo quando pedido.")
        step("O Arduino não respondeu. Tente de novo marcando 'Reset manual'.")
        return 3
    ident = port_identity(port)
    desc, bl_mhz = BOOTLOADERS.get(ident, ("bootloader desconhecido", None))
    say(f"   bootloader: {desc} em {port}" + (f" (USB {ident[0]:04X}:{ident[1]:04X})" if ident else ""))
    if bl_mhz is None and sel is None:
        say("!!! Bootloader desconhecido e placa não identificada: frequência não confirmada. "
            "Gravação CANCELADA. A placa volta sozinha em ~8 s.")
        step("Não foi possível confirmar a frequência desta placa (16 ou 8 MHz). Gravação "
             "proibida por segurança: nada foi alterado.")
        return 4
    final = bl_mhz if bl_mhz is not None else sel      # o bootloader é a palavra final
    if final not in files:
        say(f"!!! O bootloader indica {final} MHz e não há versão de {final} MHz. Gravação "
            "CANCELADA (frequência errada deixa o USB sem funcionar). A placa volta sozinha em ~8 s.")
        step(mhz_block_message(final))
        return 4
    if final != sel:
        _mhz_step(final)
    hexsel = files[final]
    trimmed, used = app_region_hex(hexsel)
    say(f"   versão escolhida: {hexsel.name} ({used} bytes de programa, {final} MHz)")
    step("Arduino pronto para a gravação.")

    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    cmd = [avrdude, f"-C{conf}", "-patmega32u4", "-cavr109", f"-P{port}", "-b57600", "-D"]
    if backup:
        bk = BACKUP_DIR / f"{stamp}_{safe_name(state.get('version') or state['kind'] or 'desconhecido')}.hex"
        say(f"== Backup + gravação (avrdude, uma sessão) ==\n   backup -> backups\\{bk.name}")
        step("Salvando uma cópia do programa atual...")
        cmd.append(f"-Uflash:r:{bk}:i")
    else:
        bk = None
        say("== Gravação (avrdude) ==")
    step("Gravando o novo programa...")
    cmd.append(f"-Uflash:w:{trimmed}:i")
    r = subprocess.run(cmd, capture_output=True, text=True, creationflags=NO_WINDOW)
    log = (r.stdout + r.stderr).splitlines()
    for line in log:
        if re.search(r"verified|error|Error|mismatch|Writing \d+ bytes to output|can't|cannot", line):
            say("   " + line.strip())
    try:
        trimmed.unlink()
    except OSError:
        pass
    if bk is not None and bk.exists():
        (bk.with_suffix(".txt")).write_text(
            f"Backup da flash inteira (32 KB, inclui o bootloader em 0x7000-0x7FFF)\n"
            f"data: {stamp}\nfirmware detectado antes: {state['label']}\n"
            f"bootloader: {desc} ({port})\ngravado em seguida: {hexsel.name}\n"
            f"restaurar: restaurar_firmware.py --hex \"backups\\{bk.name}\"\n", encoding="utf-8")
    if r.returncode != 0:
        say("!!! avrdude falhou." + ("" if bk is None else
                                    " O backup foi salvo." if bk.exists() else
                                    " Nada foi gravado (a leitura de backup falhou primeiro)."))
        say("    Se a placa ficou sem responder: reset duplo e rode de novo.")
        step("Não foi possível gravar. Tente de novo; se o Arduino não responder, "
             "marque 'Reset manual'.")
        return 5
    step("Gravação concluída e conferida.")

    step("Reiniciando o Arduino...")
    say("== Aguardando a placa voltar ==")
    st = wait_board()
    say(f"   agora: {st['label']}")
    if st["kind"] == "cdc":
        for line in cdc_query(st["port"], ["0 INFO", "0 STAT"]):
            say(f"   {st['port']} <- {line}")
    if expect and st["kind"] != expect:
        say(f"!!! Esperado firmware '{expect}', mas a placa voltou como: {st['label']}")
        step("O Arduino voltou de um jeito diferente do esperado.")
        return 6
    step({"hid": "Arduino no modo HID com sucesso!",
          "cdc": "Arduino no modo Serial com sucesso!"}.get(st["kind"], "Arduino pronto."))
    say("\nPronto.")
    return 0
