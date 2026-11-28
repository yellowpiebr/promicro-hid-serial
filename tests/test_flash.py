"""Full flash, backup and restore flow, with the virtual board."""
import json
import unittest

import backup
import fwflash
import programmer
from fakeboard import CDC_FILES, HID_FILES, HID16, FakeBoard, install


class FlashCase(unittest.TestCase):
    def setUp(self):
        self.board = FakeBoard()

    def go(self, files=CDC_FILES, expect="cdc", **kw):
        self.steps = install(self.board, self)
        return fwflash.flash(files, expect=expect, **kw)

    def writes(self):
        return [r for r in self.board.runs if r["kind"] == "write"]


class TestSuccess(FlashCase):
    def test_hid_to_serial_with_backup(self):
        original = self.board.app()
        rc = self.go()
        self.assertEqual(rc, fwflash.OK, self.steps)
        self.assertEqual([r["kind"] for r in self.board.runs], ["read", "write"])
        self.assertEqual(self.board.boot_entries, 2)            # separate backup and write sessions
        self.assertEqual(self.board.kind, "cdc")
        bks = backup.list_backups()
        self.assertEqual(len(bks), 1)
        self.assertTrue(bks[0].ok and bks[0].restorable, bks[0].problems)
        self.assertEqual(bks[0].meta["mhz"], 16)
        self.assertEqual(bks[0].meta["board"]["serial"], "SERIE1")
        mem = fwflash.read_hex(bks[0].path)
        self.assertEqual(bytes(mem[a] for a in range(0x7000)), original)
        self.assertIn("Arduino no modo Serial com sucesso!", self.steps)

    def test_bootloader_is_never_written(self):
        boot = [self.board.flash[a] for a in range(0x7000, 0x8000)]
        self.assertEqual(self.go(), fwflash.OK)
        self.assertEqual([self.board.flash[a] for a in range(0x7000, 0x8000)], boot)

    def test_write_is_not_cancellable(self):
        self.go()
        self.assertFalse(self.writes()[0]["cancellable"])
        self.assertTrue(self.board.runs[0]["cancellable"])      # the backup read is

    def test_8mhz_board_gets_8mhz_version(self):
        self.board = FakeBoard(mhz=8, bootloader=(0x1B4F, 0x9203), firmware=HID_FILES[8])
        self.assertEqual(self.go(), fwflash.OK)
        self.assertIn("cdc-8MHz", self.writes()[0]["path"].name)

    def test_dry_run_needs_no_avrdude(self):
        self.steps = install(self.board, self)
        fwflash.find_avrdude = lambda: (_ for _ in ()).throw(programmer.AvrdudeNotFound("x"))
        self.assertEqual(fwflash.flash(CDC_FILES, dry_run=True), fwflash.OK)
        self.assertEqual(self.board.runs, [])


class TestBackupSafety(FlashCase):
    def test_backup_read_failure_blocks_write(self):
        self.board.fail_read = "avrdude: butterfly_recv(): programmer is not responding"
        self.assertEqual(self.go(), fwflash.BACKUP_FAILED)
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.board.kind, "hid")                # nothing changed
        self.assertEqual(backup.list_backups(), [])             # incomplete copy discarded

    def test_corrupt_backup_blocks_write(self):
        self.board.corrupt_backup = True
        self.assertEqual(self.go(), fwflash.BACKUP_FAILED)
        self.assertEqual(self.writes(), [])

    def test_wrong_chip_detected_on_backup(self):
        self.board.read_signature = "Device signature = 1E 95 0F (ATmega328P)\n"
        self.board.fail_read = "error"
        self.assertEqual(self.go(), fwflash.WRONG_CHIP)
        self.assertEqual(self.writes(), [])

    def test_never_touches_the_real_data_folder(self):
        import os

        import fakeboard
        import oplog
        real = os.path.join(os.environ.get("LOCALAPPDATA", ""), "ProMicroHIDSerial")
        self.assertNotEqual(os.path.normcase(str(oplog.data_dir())), os.path.normcase(real))
        self.assertTrue(str(oplog.data_dir()).startswith(fakeboard._TMP_ROOT))

    def test_backups_never_overwritten(self):
        st = {"version": "x"}
        a = backup.new_backup_path(st)
        a.write_text("ocupado")
        b = backup.new_backup_path(st)
        self.assertNotEqual(a, b)
        self.assertEqual(a.read_text(), "ocupado")

    def test_second_bootloader_must_match(self):
        self.board.second_bootloader = (0x1B4F, 0x9205)
        self.assertEqual(self.go(), fwflash.INCOMPATIBLE)
        self.assertEqual(self.writes(), [])


class TestFailures(FlashCase):
    def test_write_timeout(self):
        self.board.timeout_on = "write"
        self.assertEqual(self.go(), fwflash.TIMED_OUT)

    def test_backup_timeout_blocks_write(self):
        self.board.timeout_on = "read"
        self.assertEqual(self.go(), fwflash.BACKUP_FAILED)
        self.assertEqual(self.writes(), [])

    def test_cancel_during_backup(self):
        self.board.cancel_during_read = programmer.CancelToken()
        self.assertEqual(self.go(cancel=self.board.cancel_during_read), fwflash.CANCELLED)
        self.assertEqual(self.writes(), [])

    def test_cancel_before_start(self):
        tok = programmer.CancelToken()
        tok.cancel()
        self.assertEqual(self.go(cancel=tok), fwflash.CANCELLED)
        self.assertEqual(self.board.runs, [])

    def test_verification_not_confirmed(self):
        self.board.write_verified = False
        self.assertEqual(self.go(), fwflash.WRITE_FAILED)
        self.assertNotIn("Arduino no modo Serial com sucesso!", self.steps)

    def test_disconnect_during_write(self):
        self.board.fail_write = "avrdude: ser_open(): can't open device \"\\\\.\\COM4\""
        self.assertEqual(self.go(), fwflash.DISCONNECTED)

    def test_many_boards(self):
        self.board.count = 2
        self.assertEqual(self.go(), fwflash.MANY_BOARDS)
        self.assertEqual(self.board.boot_entries, 0)

    def test_no_version_for_frequency(self):
        self.board = FakeBoard(mhz=8, bootloader=(0x1B4F, 0x9203), firmware=HID_FILES[8])
        self.assertEqual(self.go(files={16: HID16}, expect="hid"), fwflash.BAD_MHZ)
        self.assertEqual(self.board.boot_entries, 0)

    def test_unknown_board_and_bootloader_blocked(self):
        self.board = FakeBoard(kind=None, bootloader=(0x1209, 0x7777))
        self.assertEqual(self.go(), fwflash.BAD_MHZ)
        self.assertEqual(self.writes(), [])

    def test_invalid_firmware_file(self):
        bad = HID16.parent / "nao_existe.hex"
        self.assertEqual(self.go(files={16: bad}), fwflash.BAD_FILE)
        self.assertEqual(self.board.boot_entries, 0)

    def test_unknown_com_port_ignored(self):
        self.board.unknown_new_port = True
        self.assertEqual(self.go(), fwflash.OK)
        self.assertTrue(all("COM7" not in str(r) for r in self.board.runs))


class TestRestore(FlashCase):
    def test_restore_brings_back_original(self):
        original = self.board.app()
        self.assertEqual(self.go(), fwflash.OK)                  # HID -> Serial (with backup)
        first = backup.list_backups()[0].path
        self.assertNotEqual(self.board.app(), original)
        rc = fwflash.restore(first)                              # back to the saved HID
        self.assertEqual(rc, fwflash.OK, self.steps)
        self.assertEqual(self.board.app(), original)
        self.assertEqual(self.board.kind, "hid")
        self.assertEqual(len(backup.list_backups()), 2)          # the restore also made a backup

    def test_restore_frequency_mismatch(self):
        self.go()
        bk = backup.list_backups()[0].path
        meta = json.loads(bk.with_suffix(".json").read_text(encoding="utf-8"))
        self.board.mhz, self.board.bl = 8, (0x1B4F, 0x9203)      # another board (8 MHz)
        chk = backup.verify_backup(bk)
        errors, _ = backup.check_restore(chk, {"mhz": 8})
        self.assertTrue(errors)
        self.assertEqual(meta["mhz"], 16)
        self.assertIn(fwflash.restore(bk), (fwflash.BAD_MHZ, fwflash.INCOMPATIBLE))

    def test_tampered_backup_refused(self):
        self.go()
        bk = backup.list_backups()[0].path
        bk.write_text(bk.read_text().replace("FF", "FE", 1))
        self.assertFalse(backup.verify_backup(bk).ok)
        self.assertEqual(fwflash.restore(bk), fwflash.INCOMPATIBLE)

    def test_other_board_warning(self):
        self.go()
        chk = backup.list_backups()[0]
        errors, warnings = backup.check_restore(chk, {"mhz": 16, "serial": "OUTRA"})
        self.assertFalse(errors)
        self.assertTrue(any("outra placa" in w for w in warnings))


if __name__ == "__main__":
    unittest.main()
