"""Firmware source code vs. the program vs. the published .hex files.

The full build (which checks the .hex files byte by byte) takes ~1 min and needs
arduino-cli: run `py tools\\build_firmware.py`, or set PROMICRO_BUILD_TEST=1 to
include it here.
"""
import os
import re
import subprocess
import sys
import unittest

import fakeboard  # noqa: F401  (sets up sys.path)
import hexfile
import hidproto
import usb_ids

ROOT = fakeboard.ROOT
SRC = ROOT / "firmware" / "src"


def defines(path):
    text = path.read_text(encoding="utf-8")
    return {m[1]: m[2] for m in re.finditer(r"^#define\s+(\w+)\s+(\S+)", text, re.M)}


def num(v):
    return int(v.rstrip("UL"), 0)


def device_descriptors(hex_path):
    """(class, VID, PID, bcdDevice) of each Device Descriptor in the binary."""
    m = hexfile.read_hex(hex_path)
    b = bytes(m.get(a, 0xFF) for a in range(max(m) + 1))
    out = []
    for i in range(len(b) - 18):
        if b[i] == 18 and b[i + 1] == 1 and b[i + 2:i + 4] == b"\x00\x02" and b[i + 7] == 64:
            out.append((b[i + 4], int.from_bytes(b[i + 8:i + 10], "little"),
                        int.from_bytes(b[i + 10:i + 12], "little"), int.from_bytes(b[i + 12:i + 14], "little")))
    return out


class TestSourcesMatchProgram(unittest.TestCase):
    def test_every_published_firmware_has_source(self):
        for f in sorted((ROOT / "firmware").glob("*.hex")):
            sketch = "HIDBridge" if "-hid-" in f.name else "HIDBridge_CDC"
            ino = SRC / sketch / f"{sketch}.ino"
            self.assertTrue(ino.exists(), f.name)
            version = re.search(r'#define FW_VERSION\s+"([\d.]+)"', ino.read_text(encoding="utf-8"))[1]
            self.assertIn(f"-{version}-", f.name, "source version and file version do not match")

    def test_protocol_constants(self):
        d = defines(SRC / "HIDBridge" / "Protocol.h")
        self.assertEqual(num(d["HB_PROTO_VERSION"]), hidproto.PROTO_VERSION)
        self.assertEqual(num(d["HB_FEATURE_ID"]), hidproto.REPORT_ID)
        self.assertEqual(num(d["HB_REPORT_LEN"]), hidproto.REPORT_LEN)
        self.assertEqual(num(d["HB_DATA_MAX"]), hidproto.DATA_MAX)
        for name in ("CMD_PING", "CMD_STAT", "CMD_USB", "CMD_VERSION", "CMD_RESET", "CMD_CONFIG",
                     "CMD_KEY", "CMD_MOUSE", "CMD_BOOT", "CMD_EMERGENCY", "ST_OK", "ST_BUSY", "ST_QUEUED"):
            self.assertEqual(num(d[name]), getattr(hidproto, name), name)
        for name, value in ((k, v) for k, v in d.items() if k.startswith("ST_") and num(v) >= 0x10):
            self.assertEqual(hidproto.STATUS_NAMES[num(value)], name[3:], name)

    def test_usb_identity_matches_usb_ids(self):
        for sketch in ("HIDBridge", "HIDBridge_CDC"):
            text = (SRC / sketch / "UsbIdentity.h").read_text(encoding="utf-8")
            self.assertIn(f"HB_USB_VID           0x{usb_ids.FIRMWARE_VID:04X}", text, sketch)
            for pid, mhz in usb_ids.FIRMWARE_PIDS.items():
                self.assertIn(f"0x{pid:04X}", text, (sketch, mhz))

    def test_published_hex_identity(self):
        # the descriptor served by the firmware (its own bcdDevice) has the clock's PID
        expect = {"hid": (0x00, 0x0200), "cdc": (0xEF, 0x0120)}
        for f in sorted((ROOT / "firmware").glob("*.hex")):
            kind = "hid" if "-hid-" in f.name else "cdc"
            mhz = 16 if "16MHz" in f.name else 8
            pid = next(p for p, m in usb_ids.FIRMWARE_PIDS.items() if m == mhz)
            cls, bcd = expect[kind]
            self.assertIn((cls, usb_ids.FIRMWARE_VID, pid, bcd), device_descriptors(f), f.name)


@unittest.skipUnless(os.environ.get("PROMICRO_BUILD_TEST") == "1", "set PROMICRO_BUILD_TEST=1")
class TestReproducibleBuild(unittest.TestCase):
    def test_build_matches_published(self):
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "build_firmware.py")],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
