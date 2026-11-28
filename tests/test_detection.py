"""Board and clock identification, HID protocol and avrdude diagnosis."""
import sys
import threading
import unittest

import fakeboard  # noqa: F401
import hidproto
import programmer
import usbdetect


class TestFrequency(unittest.TestCase):
    def test_hid_pids(self):
        self.assertEqual(usbdetect.board_mhz({"kind": "hid", "vidpid": (0x1209, 1)}), 16)
        self.assertEqual(usbdetect.board_mhz({"kind": "hid", "vidpid": (0x1209, 2)}), 8)

    def test_bootloaders(self):
        self.assertEqual(usbdetect.board_mhz({"kind": "bootloader", "vidpid": (0x2341, 0x0036)}), 16)
        self.assertEqual(usbdetect.board_mhz({"kind": "bootloader", "vidpid": (0x1B4F, 0x9203)}), 8)
        self.assertIsNone(usbdetect.board_mhz({"kind": "bootloader", "vidpid": (0x1209, 0x7777)}))

    def test_factory_sketches(self):
        self.assertEqual(usbdetect.board_mhz({"kind": "cdc", "vidpid": (0x2341, 0x8036)}), 16)
        self.assertEqual(usbdetect.board_mhz({"kind": "cdc", "vidpid": (0x1B4F, 0x9204)}), 8)
        self.assertIsNone(usbdetect.board_mhz({"kind": "cdc", "vidpid": (0x2341, 0x9999)}))
        self.assertIsNone(usbdetect.board_mhz({"kind": None}))

    def test_board_ports(self):
        self.assertTrue(usbdetect.is_board_port((0x2341, 0x0036)))
        self.assertTrue(usbdetect.is_board_port((0x1B4F, 0x1234)))
        self.assertFalse(usbdetect.is_board_port((0x0403, 0x6001)))     # FTDI adapter
        self.assertFalse(usbdetect.is_board_port(None))                 # Bluetooth/not USB


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class TestPowerShellOutput(unittest.TestCase):
    """PowerShell output with accents (cp850 "ç" = 0x87) used to be lost entirely."""

    def test_accents_are_kept(self):
        errors = []
        old = threading.excepthook
        threading.excepthook = lambda a: errors.append(a.exc_value)
        try:
            r = usbdetect.ps("Write-Output 'ação ç ã'; Write-Error 'falha: exceção'")
        finally:
            threading.excepthook = old
        self.assertEqual(errors, [])
        self.assertIn("ação ç ã", r.stdout)
        self.assertIn("exceção", r.stderr)

    def test_always_strings(self):
        r = usbdetect.ps("exit 3")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (3, "", ""))


class TestHidProtocol(unittest.TestCase):
    def test_crc8_vector(self):
        self.assertEqual(hidproto.crc8(b"123456789"), 0xF4)       # CRC-8/SMBUS

    def test_request_layout(self):
        r, seq = hidproto.build_request(hidproto.CMD_BOOT, data=b"BOOT", seq=0x1234)
        self.assertEqual(len(r), 64)
        self.assertEqual(r[:8], bytes([1, 2, 0x7E, 0, 0x34, 0x12, 0, 4]))
        self.assertEqual(r[8:12], b"BOOT")
        self.assertEqual(r[63], hidproto.crc8(r[1:63]))

    def test_parse_rejects_bad_crc(self):
        r, _ = hidproto.build_request(hidproto.CMD_VERSION, seq=7)
        self.assertIsNotNone(hidproto.parse_response(r))
        bad = bytearray(r)
        bad[10] ^= 1
        self.assertIsNone(hidproto.parse_response(bytes(bad)))


class TestDiagnose(unittest.TestCase):
    def d(self, **kw):
        return programmer.diagnose(programmer.AvrResult(**kw), "A gravação")

    def test_success(self):
        self.assertIsNone(self.d(rc=0, output=fakeboard.SIG_OK + "100 bytes of flash verified"))

    def test_codes(self):
        self.assertEqual(self.d(rc=None, output="", timed_out=True)[0], 9)
        self.assertEqual(self.d(rc=None, output="", cancelled=True)[0], 1)
        self.assertEqual(self.d(rc=1, output="Device signature = 1E 95 0F")[0], 10)
        self.assertEqual(self.d(rc=1, output="ser_open(): can't open device")[0], 12)
        self.assertEqual(self.d(rc=1, output="programmer is not responding")[0], 12)
        self.assertEqual(self.d(rc=1, output="verification error, first mismatch at byte")[0], 5)
        self.assertEqual(self.d(rc=3, output="erro qualquer")[0], 5)

    def test_success_text_with_error_words_is_not_failure(self):
        self.assertIsNone(self.d(rc=0, output=fakeboard.SIG_OK + "timeout ok"))

    def test_verified_bytes(self):
        r = programmer.AvrResult(0, "14324 bytes of flash verified")
        self.assertEqual(r.verified_bytes, 14324)
        self.assertEqual(programmer.AvrResult(0, fakeboard.SIG_OK).signature, "1E 95 87")


if __name__ == "__main__":
    unittest.main()
