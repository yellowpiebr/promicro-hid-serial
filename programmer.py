"""Running avrdude: timeout, controlled cancellation and diagnosis.

avrdude is the one from the "Arduino AVR Boards" package (or the one bundled in
the .exe). All of its output goes to the operation log.
"""
from __future__ import annotations

import glob
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import oplog
from usb_ids import SIGNATURE
from usbdetect import NO_WINDOW

BASE = Path(__file__).resolve().parent
RES = Path(getattr(sys, "_MEIPASS", BASE))          # .exe: bundled resources
BUNDLED_AVRDUDE = RES / "avrdude" / "avrdude.exe"
BUNDLED_AVRDUDE_CONF = RES / "avrdude" / "avrdude.conf"
DEFAULT_TIMEOUT = float(os.environ.get("PROMICRO_AVRDUDE_TIMEOUT", "90"))


class AvrdudeNotFound(RuntimeError):
    pass


class CancelToken:
    """Cancellation request from the interface (thread-safe)."""

    def __init__(self):
        self._ev = threading.Event()

    def cancel(self) -> None:
        self._ev.set()

    @property
    def cancelled(self) -> bool:
        return self._ev.is_set()


@dataclass
class AvrResult:
    rc: Optional[int]
    output: str
    timed_out: bool = False
    cancelled: bool = False
    duration: float = 0.0

    @property
    def signature(self) -> Optional[str]:
        m = re.search(r"Device signature = ((?:[0-9A-Fa-f]{2} ?){3})", self.output)
        return m.group(1).strip().upper() if m else None

    @property
    def verified_bytes(self) -> Optional[int]:
        m = re.search(r"(\d+) bytes of flash verified", self.output)
        return int(m.group(1)) if m else None


def find_avrdude() -> tuple[str, str]:
    """(avrdude.exe, avrdude.conf): the one bundled in the .exe, else the Arduino IDE's."""
    if BUNDLED_AVRDUDE.exists() and BUNDLED_AVRDUDE_CONF.exists():
        return str(BUNDLED_AVRDUDE), str(BUNDLED_AVRDUDE_CONF)
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "Arduino15" / "packages" / "arduino" / "tools" / "avrdude"
    for exe in sorted(glob.glob(str(base / "*" / "bin" / "avrdude.exe")), reverse=True):
        conf = Path(exe).parents[1] / "etc" / "avrdude.conf"
        if conf.exists():
            return exe, str(conf)
    raise AvrdudeNotFound("avrdude não encontrado. Instale 'Arduino AVR Boards' no Arduino IDE "
                          "(Ferramentas > Placa > Gerenciador de placas) ou use o .exe, que já o traz.")


def run(args: list[str], *, timeout: float = DEFAULT_TIMEOUT, cancel: Optional[CancelToken] = None,
        cancellable: bool = True) -> AvrResult:
    """Runs avrdude and returns the exit code, the full output and why it stopped.

    Args:
        timeout: seconds until it is interrupted (the process is killed).
        cancel: token from the interface; honored only if ``cancellable``.
        cancellable: False while WRITING the flash (stopping halfway would leave the
            program incomplete; the bootloader would survive, but it is better to finish).
    """
    oplog.detail("avrdude " + " ".join(args[1:]))
    t0 = time.monotonic()
    try:
        p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    except OSError as exc:
        return AvrResult(None, f"não foi possível iniciar o avrdude: {exc}")
    chunks: list[str] = []
    reader = threading.Thread(target=lambda: chunks.extend(p.stdout), daemon=True)
    reader.start()
    timed_out = cancelled = False
    while p.poll() is None:
        if time.monotonic() - t0 > timeout:
            timed_out = True
            p.kill()
            break
        if cancellable and cancel is not None and cancel.cancelled:
            cancelled = True
            p.terminate()
            break
        time.sleep(0.1)
    try:
        p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        p.kill()
    reader.join(timeout=5)
    out = "".join(chunks)
    for line in out.splitlines():
        oplog.detail(line)
    return AvrResult(p.returncode, out, timed_out, cancelled, round(time.monotonic() - t0, 1))


def diagnose(res: AvrResult, action: str) -> Optional[tuple[int, str]]:
    """None if everything went well; otherwise (code, plain message).

    Codes: 1 cancelled, 5 failure/verification, 9 timeout, 10 wrong chip,
    12 board disconnected/bootloader exited.
    """
    out = res.output.lower()
    if res.cancelled:
        return 1, f"{action} cancelada pelo usuário. A placa volta ao programa anterior em ~8 s."
    if res.timed_out:
        return 9, (f"{action} demorou demais e foi interrompida. Desconecte e reconecte a placa "
                   "e tente de novo.")
    sig = res.signature
    if sig and sig != SIGNATURE:
        return 10, f"O chip respondeu com a assinatura {sig}: não é um ATmega32U4. Nada foi gravado."
    if res.rc == 0:
        return None
    if re.search(r"can.t open|cannot open|could not open|no such file|access is denied|acesso negado", out):
        return 12, "A porta da placa sumiu ou está em uso (placa desconectada ou bootloader encerrado)."
    if re.search(r"not responding|butterfly_recv|ser_recv|timeout|programmer is not", out):
        return 12, "O bootloader parou de responder (placa desconectada ou reiniciada)."
    if re.search(r"verification (error|mismatch)|mismatch at|verify error|first mismatch", out):
        return 5, "A verificação falhou: o conteúdo gravado não confere com o arquivo."
    return 5, f"{action} falhou (avrdude terminou com código {res.rc})."
