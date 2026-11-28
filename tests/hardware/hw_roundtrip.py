"""Teste com a PLACA REAL (grava firmware de verdade). Não roda nos testes automáticos.

    py tests\\hardware\\hw_roundtrip.py

Sequência (cada gravação faz backup antes, como na interface):
  1. identifica a placa;
  2. grava o modo Serial;
  3. grava o modo HID;
  4. restaura o backup feito no passo 2 (o estado original da placa);
  5. confere que o programa na placa é o mesmo do início.

Requisitos: uma única placa compatível conectada, avrdude (Arduino IDE).
Duração: ~1 minuto. A placa termina no mesmo modo e com o mesmo programa do início.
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
    print(f"Placa: {st['label']} | frequência: {st.get('mhz')} | placas: {st.get('count')}")
    if st.get("count") != 1:
        print("Conecte exatamente uma placa.")
        return 2
    answer = input("Este teste GRAVA a placa 3 vezes (com backup antes de cada uma). Digite SIM: ")
    if answer.strip().lstrip("﻿") != "SIM":
        print("Cancelado: nada foi gravado.")
        return 1
    results = []

    def run(title, fn):
        print(f"\n== {title} ==")
        oplog.begin("teste de hardware - " + title)
        rc = fn()
        oplog.end(rc, title)
        results.append((title, rc))
        print(f"  -> código {rc}")
        return rc

    start = backup.list_backups()
    if run("modo Serial", lambda: fwflash.flash(CDC, expect="cdc")) != 0:
        return 1
    serial_state = fwflash.detect_board()
    print(f"\n  modo Serial: {serial_state['label']} | VID:PID {serial_state.get('vidpid')} | "
          f"bcd {serial_state.get('release')} | {serial_state.get('manufacturer')} / "
          f"{serial_state.get('product')} | nº de série {serial_state.get('serial')}")
    usb_reply = [ln for ln in fwflash.cdc_query(serial_state["port"], ["0 USB"]) if ln.startswith("OK 0")]
    print(f"  comando USB: {usb_reply}")
    if not usb_reply or "rev=" not in usb_reply[0]:
        print("  o firmware Serial não respondeu ao comando USB")
        results.append(("comando USB", 6))
    first = [b for b in backup.list_backups() if b.path not in {s.path for s in start}][-1]
    original = fwflash.read_hex(first.path)
    if run("modo HID", lambda: fwflash.flash(HID, expect="hid")) != 0:
        return 1
    if run("restaurar o backup inicial", lambda: fwflash.restore(first.path)) != 0:
        return 1
    newest = backup.list_backups()[0]          # backup feito antes da restauração (= modo HID)
    print(f"\nBackup inicial: {first.path.name}")
    final_state = fwflash.detect_board()
    print(f"Placa agora: {final_state['label']}")
    # o programa restaurado é confirmado pelo avrdude (verificação byte a byte) e pelo modo
    ok = all(rc == 0 for _, rc in results) and final_state.get("kind") == st.get("kind")
    print("\nRESULTADO:", "OK" if ok else "FALHA", [r for r in results])
    # sem apagar o chip (-D), restos de firmwares antigos ficam na flash; o backup os inclui
    print(f"Área usada no backup inicial: até 0x{max(a for a, v in original.items() if a < 0x7000 and v != 0xFF):04X}; "
          f"backups criados: {len(backup.list_backups()) - len(start)} (último: {newest.path.name})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
