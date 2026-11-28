"""Flash backups: unique names, metadata, integrity and compatibility.

Each backup is a pair of files in the data folder (oplog.data_dir()/backups):
  YYYYMMDD-HHMMSS_<firmware>.hex   read of the whole flash (32 KB) by avrdude
  YYYYMMDD-HHMMSS_<firmware>.json  metadata: date, board, clock, USB, SHA-256

A backup is never overwritten: if the name exists, it gets a suffix.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import oplog
from hexfile import HexError, read_hex, validate_firmware
from i18n import t
from usb_ids import BOOT_START

TOOL = "Pro Micro HID Serial"
META_VERSION = 1


def backups_dir() -> Path:
    p = oplog.data_dir() / "backups"
    p.mkdir(exist_ok=True)
    return p


def _safe(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9.\-]+", "_", text).strip("_")[:40] or "desconhecido"


def new_backup_path(state: dict) -> Path:
    """A new path that does not overwrite any existing backup."""
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    name = _safe(state.get("version") or state.get("kind") or "desconhecido")
    p = backups_dir() / f"{stamp}_{name}.hex"
    n = 1
    while p.exists() or p.with_suffix(".json").exists():
        n += 1
        p = backups_dir() / f"{stamp}_{name}_{n}.hex"
    return p


def write_metadata(hex_path: Path, state: dict, bootloader: dict, mhz: int) -> dict:
    """Writes the backup's .json and returns the metadata."""
    raw = hex_path.read_bytes()
    mem = read_hex(hex_path)
    rep = validate_firmware(hex_path, allow_boot_region=True)
    vp = state.get("vidpid")
    meta = {
        "meta_version": META_VERSION, "tool": TOOL,
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "file": hex_path.name, "sha256": hashlib.sha256(raw).hexdigest(),
        "flash_bytes": len(mem), "app_bytes": rep.app_bytes, "empty": rep.app_bytes == 0,
        "mhz": mhz,
        "board": {"kind": state.get("kind"), "mode": state.get("mode", ""),
                  "label": state.get("label", ""), "version": state.get("version", ""),
                  "vidpid": f"{vp[0]:04X}:{vp[1]:04X}" if vp else "",
                  "manufacturer": state.get("manufacturer", ""), "product": state.get("product", ""),
                  "serial": state.get("serial", "")},
        "bootloader": {"vidpid": bootloader.get("vidpid", ""), "description": bootloader.get("desc", ""),
                       "port": bootloader.get("port", "")},
    }
    hex_path.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                            encoding="utf-8")
    return meta


@dataclass
class BackupCheck:
    path: Path
    ok: bool
    problems: list[str] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    restorable: bool = False          # intact and contains a program (not an empty board)


def verify_backup(hex_path: Path) -> BackupCheck:
    """Checks a backup: metadata, SHA-256, HEX structure and content.

    A backup of an empty board (no program) is intact, but cannot be restored.
    """
    hex_path = Path(hex_path)
    chk = BackupCheck(hex_path, False)
    meta_path = hex_path.with_suffix(".json")
    if not hex_path.exists():
        chk.problems.append(t("bk_hex_missing"))
        return chk
    if not meta_path.exists():
        chk.problems.append(t("bk_meta_missing"))
    else:
        try:
            chk.meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except ValueError:
            chk.problems.append(t("bk_meta_corrupt"))
    if chk.meta:
        if hashlib.sha256(hex_path.read_bytes()).hexdigest() != chk.meta.get("sha256"):
            chk.problems.append(t("bk_sha_mismatch"))
        if chk.meta.get("mhz") not in (8, 16):
            chk.problems.append(t("bk_no_mhz"))
    try:
        mem = read_hex(hex_path)
        if 0 not in mem or max(mem) < BOOT_START - 1:
            chk.problems.append(t("bk_partial"))
    except HexError as exc:
        chk.problems.append(t("bk_bad_hex", err=exc))
        return chk
    chk.ok = not chk.problems
    rep = validate_firmware(hex_path, allow_boot_region=True)
    chk.restorable = chk.ok and rep.ok
    if chk.ok and not rep.ok:
        chk.problems.append(t("bk_empty_board"))
    return chk


def list_backups() -> list[BackupCheck]:
    """All backups, newest first, already checked."""
    return [verify_backup(p) for p in sorted(backups_dir().glob("*.hex"), reverse=True)]


def check_restore(chk: BackupCheck, board: dict) -> tuple[list[str], list[str]]:
    """Compatibility of a backup with the connected board: (errors, warnings)."""
    errors, warnings = [], []
    if not chk.ok:
        errors += chk.problems or [t("bk_invalid")]
    elif not chk.restorable:
        errors.append(t("bk_nothing_to_restore"))
    mhz, bmhz = chk.meta.get("mhz"), board.get("mhz")
    if mhz and bmhz and mhz != bmhz:
        errors.append(t("bk_mhz_mismatch", mhz=mhz, board=bmhz))
    if mhz and not bmhz:
        warnings.append(t("bk_mhz_later", mhz=mhz))
    bser, cser = chk.meta.get("board", {}).get("serial"), board.get("serial")
    if bser and cser and bser != cser:
        warnings.append(t("bk_other_board", saved=bser, current=cser))
    return errors, warnings
