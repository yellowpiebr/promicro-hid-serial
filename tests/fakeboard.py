"""Virtual board for the tests: 32 KB flash, bootloader and a fake avrdude.

Replaces, in the ``fwflash`` module, only the functions that touch hardware
(USB, registry, avrdude). All the decision, backup and verification logic is
the real one.
"""
import os
import re
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import fwflash  # noqa: E402
import hexfile  # noqa: E402
import i18n  # noqa: E402
import oplog  # noqa: E402
import programmer  # noqa: E402

# The tests check messages in Portuguese, whatever the language of the PC running
# them; tests/test_i18n.py covers English.
i18n.set_language("pt")

# Every test uses temporary data folders, never the user's real one
# (%LOCALAPPDATA%\ProMicroHIDSerial); they are all removed when the tests end.
import atexit  # noqa: E402
import shutil  # noqa: E402

_TMP_ROOT = tempfile.mkdtemp(prefix="promicro_tests_")
atexit.register(shutil.rmtree, _TMP_ROOT, ignore_errors=True)
os.environ["PROMICRO_DATA_DIR"] = tempfile.mkdtemp(dir=_TMP_ROOT)

FW = ROOT / "firmware"
HID16, HID8 = FW / "HIDBridge-2.0.0-hid-16MHz.hex", FW / "HIDBridge-2.0.0-hid-8MHz.hex"
CDC16, CDC8 = FW / "HIDBridge-1.2.0-cdc-16MHz.hex", FW / "HIDBridge-1.2.0-cdc-8MHz.hex"
HID_FILES = {16: HID16, 8: HID8}
CDC_FILES = {16: CDC16, 8: CDC8}
SIG_OK = "Device signature = 1E 95 87 (ATmega32U4)\n"


def _program(path):
    mem = hexfile.read_hex(path)
    return bytes(mem.get(a, 0xFF) for a in range(max(a for a in mem if a < 0x7000) + 1))


_KNOWN = None


def kind_of(app: bytes):
    """Mode of the firmware in the flash (compared with the known firmwares)."""
    global _KNOWN
    if _KNOWN is None:
        _KNOWN = [(_program(f), "hid" if "-hid-" in f.name else "cdc")
                  for f in (HID16, HID8, CDC16, CDC8)]
    for prog, kind in _KNOWN:
        if app.startswith(prog):
            return kind
    return None


class FakeBoard:
    """State of a board: mode, clock, flash and bootloader."""

    def __init__(self, kind="hid", mhz=16, bootloader=(0x2341, 0x0036), firmware=HID16,
                 count=1, serial="SERIE1"):
        self.kind, self.mhz, self.bl, self.count, self.serial = kind, mhz, bootloader, count, serial
        self.flash = {a: 0xFF for a in range(0x8000)}
        for a in range(0x7000, 0x8000):           # "bootloader" that must never change
            self.flash[a] = (a * 7) & 0xFF
        if firmware:
            self.load(firmware)
        self.in_boot = False
        self.boot_entries = 0
        self.runs: list[dict] = []
        self.fail_read = self.fail_write = None   # avrdude error output to simulate
        self.corrupt_backup = False
        self.read_signature = SIG_OK
        self.write_verified = True
        self.timeout_on = None                    # "read" or "write"
        self.cancel_during_read = None            # CancelToken to trigger during the read
        self.second_bootloader = None             # different identity on the 2nd entry
        self.unknown_new_port = False

    def load(self, path):
        for a, v in hexfile.read_hex(path).items():
            if a < 0x7000:
                self.flash[a] = v

    def app(self):
        return bytes(self.flash[a] for a in range(0x7000))

    def state(self, query=True):
        if self.in_boot:
            return {"kind": "bootloader", "port": "COM4", "vidpid": self.bl, "mode": "Bootloader",
                    "label": "bootloader", "mhz": {(0x2341, 0x0036): 16, (0x1B4F, 0x9203): 8}.get(self.bl),
                    "count": self.count}
        if self.kind is None:
            return {"kind": None, "label": "nada", "mhz": None, "count": self.count}
        pid = 1 if self.mhz == 16 else 2
        st = {"kind": self.kind, "vidpid": (0x1209, pid), "label": f"{self.kind} {self.mhz}",
              "version": f"firmware {self.kind}", "serial": self.serial, "mhz": self.mhz,
              "count": self.count}
        if self.kind == "hid":
            st["path"] = "HIDPATH"
        else:
            st["port"] = "COM8"
        return st


def install(board: FakeBoard, test):
    """Connects the virtual board to fwflash; restores everything at the end of the test."""
    data = tempfile.mkdtemp(prefix="board_", dir=_TMP_ROOT)
    old_env = os.environ.get("PROMICRO_DATA_DIR")
    os.environ["PROMICRO_DATA_DIR"] = data
    saved = {n: getattr(fwflash, n) for n in ("detect_board", "active_ports", "port_identity",
                                              "enter_bootloader", "find_avrdude", "cdc_query")}
    saved_run = programmer.run
    steps = []
    oplog.set_handlers(step=steps.append, say=lambda m="": None)
    i18n.set_language("pt")

    def enter_bootloader(state, method="auto"):
        board.boot_entries += 1
        board.in_boot = True
        if board.boot_entries == 2 and board.second_bootloader:
            board.bl = board.second_bootloader
        return method != "manual"

    def active_ports():
        ports = set()
        if board.in_boot:
            ports.add("COM4")
        if board.kind == "cdc" and not board.in_boot:
            ports.add("COM8")
        if board.unknown_new_port and board.boot_entries:
            ports.add("COM7")
        return ports

    def port_identity(com):
        if com == "COM4":
            return board.bl
        if com == "COM8":
            return (0x1209, 1 if board.mhz == 16 else 2)
        return None

    def fake_run(args, *, timeout=90, cancel=None, cancellable=True):
        op = next(a for a in args if a.startswith("-Uflash:"))
        kind = "read" if ":r:" in op else "write"
        path = Path(re.match(r"-Uflash:[rw]:(.*):i$", op).group(1))
        board.runs.append({"kind": kind, "cancellable": cancellable, "path": path})
        if not board.in_boot:
            return programmer.AvrResult(1, "avrdude: ser_open(): can't open device \"COM4\"")
        if board.timeout_on == kind:
            return programmer.AvrResult(None, SIG_OK, timed_out=True)
        if kind == "read":
            if board.cancel_during_read is not None:
                board.cancel_during_read.cancel()
                board.in_boot = False
                return programmer.AvrResult(None, SIG_OK, cancelled=True)
            if board.fail_read:
                return programmer.AvrResult(1, board.read_signature + board.fail_read)
            hexfile.write_hex(dict(board.flash), path)
            if board.corrupt_backup:
                path.write_text(path.read_text().replace(":10000000", ":10000001", 1))
            board.in_boot = False                 # 'E': back to the old program
            return programmer.AvrResult(0, board.read_signature + "Writing 32768 bytes to output file")
        if board.fail_write:
            board.in_boot = False
            return programmer.AvrResult(1, SIG_OK + board.fail_write)
        mem = hexfile.read_hex(path)
        assert max(mem) < 0x7000, "the bootloader must never be written"
        for a, v in mem.items():
            board.flash[a] = v
        board.kind = kind_of(board.app()) or board.kind   # like the real board: by the program
        board.in_boot = False
        out = SIG_OK + (f"{len(mem)} bytes of flash verified" if board.write_verified else "")
        return programmer.AvrResult(0, out)

    fwflash.detect_board = lambda query=True: board.state(query)
    fwflash.active_ports = active_ports
    fwflash.port_identity = port_identity
    fwflash.enter_bootloader = enter_bootloader
    fwflash.find_avrdude = lambda: ("avrdude.exe", "avrdude.conf")
    fwflash.cdc_query = lambda com, lines, wait_ms=1500: []
    programmer.run = fake_run
    clock = [0.0]                                 # fake clock: advances on sleep

    def fake_sleep(s):
        clock[0] += s

    def fake_monotonic():
        clock[0] += 0.001
        return clock[0]
    fwflash.time = types.SimpleNamespace(monotonic=fake_monotonic, sleep=fake_sleep)

    def cleanup():
        for n, v in saved.items():
            setattr(fwflash, n, v)
        programmer.run = saved_run
        fwflash.time = __import__("time")
        if old_env is None:
            os.environ.pop("PROMICRO_DATA_DIR", None)
        else:
            os.environ["PROMICRO_DATA_DIR"] = old_env
    test.addCleanup(cleanup)
    return steps
