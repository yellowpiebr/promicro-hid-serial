"""Pro Micro HID Serial - orchestrates flashing the Pro Micro (ATmega32U4).

``flash`` flow (each stage is shown in the interface - see oplog.STAGES):
  1. validates the firmware file(s) and identifies the board (mode, clock,
     number of connected boards);
  2. enters the Caterina bootloader (BOOT over HID, 1200-baud touch or manual
     reset) and confirms the clock from the bootloader's identity;
  3. BACKUP: reads the whole flash into the backups folder and checks the copy
     (SHA-256, structure, metadata). If this fails, NOTHING is written;
  4. the bootloader returns the board to the old (intact) program; enters the
     bootloader again and checks that it is the same one;
  5. writes only the application area (< 0x7000) and requires avrdude's
     verification;
  6. waits for the board to come back and confirms the expected mode.

The bootloader and the fuses are never written.

This module still exports the names used by the interface and the launcher
(detect_board, flash, find_avrdude, app_region_hex, RES, NO_WINDOW...).
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

import backup
import hidproto
import oplog
import programmer
from hexfile import HexError, app_region_hex, read_hex, validate_firmware, write_hex  # noqa: F401
from programmer import (BUNDLED_AVRDUDE, BUNDLED_AVRDUDE_CONF, RES, AvrdudeNotFound,  # noqa: F401
                        CancelToken, find_avrdude)
from usb_ids import BOOT_START, BOOTLOADERS, FIRMWARE_PIDS  # noqa: F401
from usbdetect import (NO_WINDOW, active_ports, board_mhz, cdc_query, cdc_touch_1200,  # noqa: F401
                       count_boards, detect_board, is_board_port, port_identity)

BASE = Path(__file__).resolve().parent
FIRMWARE_DIR = RES / "firmware"

SUCCESS = {"hid": "Arduino no modo HID com sucesso!", "cdc": "Arduino no modo Serial com sucesso!"}

# Result codes (the interface has a message for each one)
OK, CANCELLED, BAD_FILE, NO_BOOTLOADER, BAD_MHZ, WRITE_FAILED = 0, 1, 2, 3, 4, 5
WRONG_MODE, MANY_BOARDS, BACKUP_FAILED, TIMED_OUT, WRONG_CHIP = 6, 7, 8, 9, 10
INCOMPATIBLE, DISCONNECTED, NO_AVRDUDE = 11, 12, 13

RECOVERY_HINT = ("Para recuperar a placa: marque 'Reset manual', clique em um dos modos e, "
                 "quando pedido, encoste o RST no GND duas vezes. O bootloader nunca é apagado.")


# compatibility: the old name still works
def say(msg: str = "") -> None:
    oplog.say(msg)


def step(msg: str) -> None:
    oplog.step(msg)


def mhz_block_message(mhz: int) -> str:
    return (f"Esta placa é de {mhz} MHz e não há versão do programa para essa frequência; "
            "gravar outra deixaria o USB da placa sem funcionar. Gravação proibida: nada foi "
            "alterado.")


def _mhz_step(mhz: int) -> None:
    oplog.step("Placa de 3,3 V (8 MHz) identificada: será gravada a versão de 8 MHz." if mhz == 8
               else "Placa de 5 V (16 MHz) identificada.")


def _cancelled(cancel: Optional[CancelToken]) -> bool:
    return cancel is not None and cancel.cancelled


# =============================================================== bootloader
def enter_bootloader(state: dict, method: str = "auto") -> bool:
    """Puts the board into the bootloader. Returns False if a manual reset was requested."""
    if state.get("kind") == "bootloader":
        return True
    if method in ("auto", "hid") and state.get("kind") == "hid":
        oplog.say("-> comando BOOT pelo USB HID")
        if hidproto.try_command(state["path"], hidproto.CMD_BOOT, data=b"BOOT") is not None:
            return True
        oplog.say("   o firmware não aceitou o BOOT")
    if method in ("auto", "cdc") and state.get("kind") == "cdc":
        oplog.say(f"-> toque de 1200 bps em {state['port']}")
        ok, err = cdc_touch_1200(state["port"])
        if ok:
            return True
        oplog.say(f"   não foi possível abrir {state['port']}: {err}")
        oplog.step(f"A porta {state['port']} está em uso por outro programa (feche o Monitor "
                   "Serial ou outro aplicativo) ou a placa não respondeu.")
    oplog.say(">>> Dê DOIS toques rápidos de RST no GND do Pro Micro AGORA "
              "(Leonardo/Micro: aperte reset duas vezes).")
    oplog.step("Encoste o pino RST no GND duas vezes, rapidamente.")
    return False


def wait_bootloader(before: set[str], timeout: float = 15,
                    cancel: Optional[CancelToken] = None) -> Optional[str]:
    """Bootloader port. New ports with an unknown identity are ignored."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if _cancelled(cancel):
            return None
        for com in sorted(active_ports() - before):
            if is_board_port(port_identity(com)):
                return com
        for com in sorted(active_ports()):
            if port_identity(com) in BOOTLOADERS:
                return com
        time.sleep(0.1)
    return None


def wait_board(timeout: float = 15, cancel: Optional[CancelToken] = None) -> dict:
    """Waits for the board to come back in HID or Serial mode (out of the bootloader)."""
    end = time.monotonic() + timeout
    st = {"kind": None, "label": "nenhuma placa reconhecida"}
    while time.monotonic() < end:
        if _cancelled(cancel):
            return st
        time.sleep(0.7)
        if any(port_identity(c) in BOOTLOADERS for c in active_ports()):
            continue
        st = detect_board()
        if st["kind"] in ("hid", "cdc"):
            return st
    return st


def _to_bootloader(state: dict, method: str, cancel: Optional[CancelToken]):
    """Enters the bootloader: (port, identity, code). Code != 0 means it failed."""
    before = active_ports()
    manual = not enter_bootloader(state, method)
    oplog.say("   aguardando o bootloader...")
    port = wait_bootloader(before, 30 if manual else 15, cancel)
    if port is None:
        if _cancelled(cancel):
            oplog.step("Operação cancelada. Nada foi gravado.")
            return None, None, CANCELLED
        oplog.say("O bootloader não apareceu.")
        oplog.step("O Arduino não entrou no modo de gravação. Tente de novo marcando "
                   "'Reset manual'.")
        return None, None, NO_BOOTLOADER
    return port, port_identity(port), OK


# =============================================================== flashing
def flash(hexfile, *, method: str = "auto", dry_run: bool = False, expect: Optional[str] = None,
          mhz: int = 16, backup_first: bool = True, cancel: Optional[CancelToken] = None,
          timeout: Optional[float] = None, restore_check=None, from_backup: bool = False,
          **_ignored) -> int:
    """Flashes a firmware, with a mandatory backup first. Returns a code (OK = 0).

    Args:
        hexfile: a file (for ``mhz`` MHz) or ``{16: file, 8: file}``; the build is
            chosen by the board's clock (USB identity, confirmed by the bootloader).
        method: "auto" (BOOT/1200 baud) or "manual" (double reset).
        dry_run: only identifies and shows what it would do (no avrdude needed).
        expect: expected mode afterwards ("hid", "cdc" or None).
        backup_first: save and check the current flash first (default: yes).
        cancel: CancelToken; honored until the write starts.
        timeout: maximum seconds for each avrdude run.
        restore_check: function(state) -> (errors, warnings), used when restoring.
        from_backup: the file is a backup (a full flash read, bootloader area allowed).
    """
    timeout = timeout or programmer.DEFAULT_TIMEOUT
    files = ({int(k): Path(v) for k, v in hexfile.items()} if isinstance(hexfile, dict)
             else {mhz: Path(hexfile)})

    # ---- 1. files and board
    oplog.stage("detect", "run")
    for p in files.values():
        if not p.exists():
            oplog.step(f"Arquivo do programa não encontrado: {p.name}")
            oplog.stage("detect", "fail")
            return BAD_FILE
        rep = validate_firmware(p, allow_boot_region=from_backup)
        if not rep.ok:
            oplog.step(f"O arquivo {p.name} não é um firmware válido: {rep.errors[0]}")
            oplog.stage("detect", "fail")
            return BAD_FILE
        for w in rep.warnings:
            oplog.say(f"aviso ({p.name}): {w}")
    oplog.step("Procurando o Arduino...")
    state = detect_board()
    oplog.say(f"   {state['label']}  [frequência: {state.get('mhz') or 'desconhecida'}, "
              f"placas: {state.get('count', 0)}]")
    if state.get("count", 0) > 1:
        oplog.step("Há mais de um Arduino conectado. Deixe conectado só o que vai ser gravado "
                   "e tente de novo.")
        oplog.stage("detect", "fail")
        return MANY_BOARDS
    oplog.step("Arduino encontrado." if state["kind"] else
               "Arduino não reconhecido. Será preciso fazer o reset manual.")
    sel = state.get("mhz")
    if sel is not None:
        if sel not in files:
            oplog.step(mhz_block_message(sel))
            oplog.stage("detect", "fail")
            return BAD_MHZ
        _mhz_step(sel)
    if restore_check is not None:
        errors, warnings = restore_check(state)
        for w in warnings:
            oplog.step(f"Atenção: {w}.")
        if errors:
            oplog.step("Restauração recusada: " + "; ".join(errors) + ". Nada foi alterado.")
            oplog.stage("detect", "fail")
            return INCOMPATIBLE
    oplog.stage("detect", "ok")
    if dry_run:
        how = {"hid": "comando BOOT pelo HID", "cdc": f"toque de 1200 bps em {state.get('port')}",
               "bootloader": "já está no bootloader"}.get(state["kind"], "reset duplo manual")
        oplog.say(f"== Simulação ==\n   entraria no bootloader por: {how}\n   nada foi alterado.")
        if sel is None:
            oplog.step("A frequência da placa será confirmada durante a gravação.")
        for key, _ in oplog.STAGES[1:]:
            oplog.stage(key, "skip")
        oplog.step("Simulação concluída. Nada foi alterado.")
        return OK
    try:
        avrdude, conf = find_avrdude()
    except AvrdudeNotFound as exc:
        oplog.say(str(exc))
        oplog.step("A ferramenta de gravação (avrdude) não foi encontrada. Use o .exe ou "
                   "instale o Arduino IDE com 'Arduino AVR Boards'.")
        return NO_AVRDUDE
    if _cancelled(cancel):
        oplog.step("Operação cancelada. Nada foi gravado.")
        return CANCELLED

    # ---- 2. bootloader and clock
    oplog.stage("boot1", "run")
    oplog.step("Preparando o Arduino para a gravação...")
    port, ident, rc = _to_bootloader(state, method, cancel)
    if rc:
        oplog.stage("boot1", "fail")
        return rc
    desc, bl_mhz = BOOTLOADERS.get(ident, ("bootloader desconhecido", None))
    oplog.say(f"   bootloader: {desc} em {port}" + (f" (USB {ident[0]:04X}:{ident[1]:04X})" if ident else ""))
    if bl_mhz is None and sel is None:
        oplog.step("Não foi possível confirmar a frequência desta placa (16 ou 8 MHz). Gravação "
                   "proibida por segurança: nada foi alterado.")
        oplog.stage("boot1", "fail")
        return BAD_MHZ
    final = bl_mhz if bl_mhz is not None else sel      # the bootloader has the final word
    if final not in files:
        oplog.step(mhz_block_message(final))
        oplog.stage("boot1", "fail")
        return BAD_MHZ
    if final != sel:
        _mhz_step(final)
    hexsel = files[final]
    oplog.annotate(firmware=hexsel.name, mhz=final)
    oplog.stage("boot1", "ok")
    base_cmd = [avrdude, f"-C{conf}", "-patmega32u4", "-cavr109", "-b57600", "-D"]
    blinfo = {"vidpid": f"{ident[0]:04X}:{ident[1]:04X}" if ident else "", "desc": desc, "port": port}

    # ---- 3. mandatory backup
    if backup_first:
        oplog.stage("backup", "run")
        oplog.step("Salvando uma cópia do programa atual...")
        bk = backup.new_backup_path(state)
        res = programmer.run(base_cmd + [f"-P{port}", f"-Uflash:r:{bk}:i"], timeout=timeout,
                             cancel=cancel, cancellable=True)
        diag = programmer.diagnose(res, "A cópia de segurança")
        if diag is None and not bk.exists():
            diag = (BACKUP_FAILED, "O avrdude terminou, mas a cópia não foi criada.")
        if diag:
            oplog.step(diag[1])
            oplog.step("Nada foi gravado: o programa atual continua na placa.")
            oplog.stage("backup", "fail")
            for p in (bk, bk.with_suffix(".json")):
                if p.exists() and diag[0] != OK:
                    p.unlink()          # an incomplete copy is not kept as a backup
            return diag[0] if diag[0] in (CANCELLED, WRONG_CHIP) else BACKUP_FAILED
        oplog.stage("backup", "ok")
        oplog.stage("check", "run")
        try:
            backup.write_metadata(bk, state, blinfo, final)
            chk = backup.verify_backup(bk)
        except (HexError, OSError) as exc:
            chk = backup.BackupCheck(bk, False, [str(exc)])
        if not chk.ok:
            oplog.step("A cópia de segurança não passou na conferência (" + "; ".join(chk.problems)
                       + "). Nada foi gravado.")
            oplog.stage("check", "fail")
            return BACKUP_FAILED
        oplog.annotate(backup=str(bk))
        oplog.step(f"Cópia do programa atual salva e conferida ({bk.name}).")
        oplog.stage("check", "ok")

        # ---- 4. bootloader again (the read returns the board to the old program)
        if _cancelled(cancel):
            oplog.step("Operação cancelada depois da cópia. Nada foi gravado.")
            return CANCELLED
        oplog.stage("boot2", "run")
        oplog.step("Reiniciando o Arduino no modo de gravação...")
        if state["kind"] in ("hid", "cdc"):
            st2 = wait_board(15, cancel)
        else:
            time.sleep(2)
            st2 = detect_board()
        port, ident2, rc = _to_bootloader(st2, method, cancel)
        if rc:
            oplog.stage("boot2", "fail")
            return rc
        if ident2 != ident:
            oplog.step("O modo de gravação apareceu com outra identidade USB (outra placa?). "
                       "Nada foi gravado.")
            oplog.stage("boot2", "fail")
            return INCOMPATIBLE
        oplog.stage("boot2", "ok")
    else:
        for key in ("backup", "check", "boot2"):
            oplog.stage(key, "skip")

    # ---- 5. write (not cancellable) and verification
    oplog.stage("write", "run")
    try:
        trimmed, used = app_region_hex(hexsel)
    except HexError as exc:
        oplog.step(f"O arquivo não pôde ser preparado: {exc}. Nada foi gravado.")
        oplog.stage("write", "fail")
        return BAD_FILE
    oplog.say(f"   versão escolhida: {hexsel.name} ({used} bytes de programa, {final} MHz)")
    oplog.step("Gravando o novo programa... não desconecte a placa.")
    res = programmer.run(base_cmd + [f"-P{port}", f"-Uflash:w:{trimmed}:i"], timeout=timeout,
                         cancel=cancel, cancellable=False)
    try:
        trimmed.unlink()
    except OSError:
        pass
    diag = programmer.diagnose(res, "A gravação")
    if diag is None and res.verified_bytes is None:
        diag = (WRITE_FAILED, "O avrdude não confirmou a verificação da gravação.")
    if diag:
        oplog.step(diag[1])
        oplog.step(RECOVERY_HINT + (" A cópia do programa anterior está salva e pode ser restaurada "
                                    "na aba Backups." if backup_first else ""))
        oplog.stage("write", "fail")
        return diag[0]
    oplog.step(f"Gravação concluída e conferida ({res.verified_bytes} bytes verificados).")
    oplog.stage("write", "ok")

    # ---- 6. mode confirmation
    oplog.stage("confirm", "run")
    oplog.step("Reiniciando o Arduino...")
    st = wait_board()
    oplog.say(f"   agora: {st['label']}")
    if st["kind"] == "cdc":
        for line in cdc_query(st["port"], ["0 INFO", "0 STAT"]):
            oplog.say(f"   {st['port']} <- {line}")
    if expect and st["kind"] != expect:
        oplog.step("A gravação foi verificada, mas o Arduino voltou de um jeito diferente do "
                   "esperado. " + RECOVERY_HINT)
        oplog.stage("confirm", "fail")
        return WRONG_MODE
    oplog.stage("confirm", "ok")
    oplog.step(SUCCESS.get(st["kind"], "Arduino pronto."))
    return OK


def restore(backup_path: Path, *, method: str = "auto", dry_run: bool = False,
            cancel: Optional[CancelToken] = None, timeout: Optional[float] = None) -> int:
    """Restores a backup (making a new backup of the current state first).

    Checks integrity and compatibility (clock, board) before writing; the
    bootloader area contained in the backup is ignored.
    """
    chk = backup.verify_backup(Path(backup_path))
    if not chk.ok or not chk.restorable:
        oplog.step("Este backup não pode ser restaurado: " + "; ".join(chk.problems or ["inválido"]) + ".")
        return INCOMPATIBLE
    kind = chk.meta.get("board", {}).get("kind")
    return flash({chk.meta["mhz"]: Path(backup_path)}, method=method, dry_run=dry_run,
                 expect=kind if kind in ("hid", "cdc") else None, cancel=cancel, timeout=timeout,
                 restore_check=lambda st: backup.check_restore(chk, st), from_backup=True)
