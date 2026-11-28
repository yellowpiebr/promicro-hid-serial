"""Validation of Intel HEX and firmware files."""
import tempfile
import unittest
from pathlib import Path

import fakeboard  # noqa: F401  (sets up sys.path)
import hexfile


def write(text: str) -> Path:
    f = Path(tempfile.mkdtemp(dir=fakeboard._TMP_ROOT)) / "t.hex"
    f.write_text(text, encoding="ascii")
    return f


def hexdata(mem: dict) -> Path:
    f = Path(tempfile.mkdtemp(dir=fakeboard._TMP_ROOT)) / "t.hex"
    hexfile.write_hex(mem, f)
    return f


AVR = {0: 0x0C, 1: 0x94, 2: 0x5C, 3: 0x00}          # JMP: avr-gcc vector table


class TestReadHex(unittest.TestCase):
    def test_roundtrip(self):
        mem = {**AVR, 0x100: 0xAB, 0x6FFF: 0x01}
        self.assertEqual(hexfile.read_hex(hexdata(mem)), mem)

    def test_bad_checksum(self):
        with self.assertRaisesRegex(hexfile.HexError, "checksum"):
            hexfile.read_hex(write(":0400000000000000FF\n:00000001FF\n"))

    def test_missing_eof(self):
        with self.assertRaisesRegex(hexfile.HexError, "fim de arquivo"):
            hexfile.read_hex(write(":0400000000000000FC\n"))

    def test_garbage(self):
        with self.assertRaisesRegex(hexfile.HexError, "não começa"):
            hexfile.read_hex(write("isto nao e um arquivo hex\n"))

    def test_record_length_mismatch(self):
        with self.assertRaisesRegex(hexfile.HexError, "tamanho"):
            hexfile.read_hex(write(":0500000000000000FB\n:00000001FF\n"))

    def test_beyond_32k(self):
        with self.assertRaisesRegex(hexfile.HexError, "32 KB"):
            hexfile.read_hex(hexdata({0x8000: 1}))

    def test_real_firmwares_are_valid(self):
        for f in (fakeboard.HID16, fakeboard.HID8, fakeboard.CDC16, fakeboard.CDC8):
            rep = hexfile.validate_firmware(f)
            self.assertTrue(rep.ok, (f.name, rep.errors))
            self.assertFalse(rep.has_boot_region, f.name)
            self.assertGreater(rep.app_bytes, 14000)


class TestValidateFirmware(unittest.TestCase):
    def test_not_avr_program(self):
        rep = hexfile.validate_firmware(hexdata({0: 0x00, 1: 0x00, 2: 0x11}))
        self.assertFalse(rep.ok)
        self.assertIn("vetores", rep.errors[0])

    def test_empty(self):
        rep = hexfile.validate_firmware(hexdata({a: 0xFF for a in range(64)}))
        self.assertFalse(rep.ok)

    def test_firmware_too_big_is_rejected(self):
        mem = {**AVR, 0x7000: 1}                # program larger than 28,672 bytes
        rep = hexfile.validate_firmware(hexdata(mem))
        self.assertFalse(rep.ok)                # must not be written truncated
        self.assertIn("0x7000", rep.errors[0])

    def test_backup_with_bootloader_is_accepted(self):
        mem = {**AVR, 0x7000: 1, 0x7FFF: 2}     # read of the whole flash
        rep = hexfile.validate_firmware(hexdata(mem), allow_boot_region=True)
        self.assertTrue(rep.ok, rep.errors)
        self.assertTrue(rep.has_boot_region)
        self.assertTrue(rep.warnings)           # the bootloader part is ignored, with a warning

    def test_app_region_strips_bootloader(self):
        mem = {**AVR, 0x6FFF: 0x22, 0x7000: 0x33, 0x7FFF: 0x44}
        tmp, used = hexfile.app_region_hex(hexdata(mem))
        out = hexfile.read_hex(tmp)
        self.assertLess(max(out), 0x7000)
        self.assertEqual(used, 0x7000)
        self.assertEqual(out[0x6FFF], 0x22)


if __name__ == "__main__":
    unittest.main()
