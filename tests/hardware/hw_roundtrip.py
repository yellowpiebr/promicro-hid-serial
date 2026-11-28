"""Test with the REAL BOARD (actually writes firmware). Not run by the automated tests.

    py tests\\hardware\\hw_roundtrip.py

Sequence (each write makes a backup first, as in the interface):
  1. identifies the board;
  2. writes Serial mode and checks its USB identity and the USB command;
  3. writes HID mode;
  4. restores the backup made in step 2 (the board's original state);
  5. checks that the board is back in its initial mode.

Requirements: exactly one compatible board connected, avrdude (Arduino IDE).
Duration: ~1 minute. The board ends in the same mode and with the same program
as at the start (the restore is verified byte by byte by avrdude).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import backup  # noqa: E402
import fwflash  # noqa: E402
import oplog  # noqa: E402

HID = {16: ROOT / "firmware" / "HIDBridge-2.0.0-hid-16MHz.hex",
       8: ROOT / "firmware" / "HIDBridge-2.0.0-hid-8MHz.hex"}
CDC = {16: ROOT / "firmware" / "HIDBridge-1.2.0-cdc-16MHz.hex",
       8: ROOT / "firmware" / "HIDBridge-1.2.0-cdc-8MHz.hex"}


def main() -> int:
    oplog.set_handlers(step=lambda m: print("  " + m), say=lambda m="": None)
    st = fwflash.detect_board()
    print(f"Board: {st['label']} | clock: {st.get('mhz')} | boards: {st.get('count')}")
    if st.get("count") != 1:
        print("Connect exactly one board.")
        return 2
    answer = input("This test WRITES the board 3 times (with a backup before each). Type YES: ")
    if answer.strip().lstrip("﻿").upper() not in ("YES", "SIM"):
        print("Cancelled: nothing was written.")
        return 1
    results = []

    def run(title, fn):
        print(f"\n== {title} ==")
        oplog.begin("hardware test - " + title)
        rc = fn()
        oplog.end(rc, title)
        results.append((title, rc))
        print(f"  -> code {rc}")
        return rc

    start = backup.list_backups()
    if run("Serial mode", lambda: fwflash.flash(CDC, expect="cdc")) != 0:
        return 1
    serial_state = fwflash.detect_board()
    vp = serial_state.get("vidpid")
    print(f"\n  Serial mode: {serial_state['label']} | VID:PID {f'{vp[0]:04X}:{vp[1]:04X}' if vp else '-'} | "
          f"product {serial_state.get('product') or '-'} | serial number {serial_state.get('serial') or '-'}")
    usb_reply = [ln for ln in fwflash.cdc_query(serial_state["port"], ["0 USB"]) if ln.startswith("OK 0")]
    print(f"  USB command: {usb_reply}")
    if not usb_reply or "rev=" not in usb_reply[0]:
        print("  the Serial firmware did not answer the USB command")
        results.append(("USB command", 6))
    first = [b for b in backup.list_backups() if b.path not in {s.path for s in start}][-1]
    original = fwflash.read_hex(first.path)
    if run("HID mode", lambda: fwflash.flash(HID, expect="hid")) != 0:
        return 1
    if run("restore the initial backup", lambda: fwflash.restore(first.path)) != 0:
        return 1
    newest = backup.list_backups()[0]          # backup made before the restore (= HID mode)
    print(f"\nInitial backup: {first.path.name}")
    final_state = fwflash.detect_board()
    print(f"Board now: {final_state['label']}")
    # the restored program is confirmed by avrdude (byte-by-byte verification) and by the mode
    ok = all(rc == 0 for _, rc in results) and final_state.get("kind") == st.get("kind")
    print("\nRESULT:", "OK" if ok else "FAIL", [r for r in results])
    # without a chip erase (-D), leftovers of older firmware stay in the flash; the backup includes them
    print(f"Area used in the initial backup: up to 0x{max(a for a, v in original.items() if a < 0x7000 and v != 0xFF):04X}; "
          f"backups created: {len(backup.list_backups()) - len(start)} (latest: {newest.path.name})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
