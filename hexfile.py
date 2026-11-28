"""Intel HEX files: strict reading, firmware validation and bootloader trimming."""
from __future__ import annotations

import hashlib
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from usb_ids import APP_MAX, BOOT_START, FLASH_SIZE


class HexError(ValueError):
    """Invalid HEX file (structure, checksum or address)."""


def read_hex(path: Path) -> dict[int, int]:
    """Reads an Intel HEX file and returns {address: byte}.

    Raises:
        HexError: line without ':', invalid hex digits, wrong record length,
            wrong checksum, unknown record type, address beyond 32 KB or
            missing end-of-file record.
    """
    path = Path(path)
    try:
        text = path.read_text(encoding="ascii")
    except (UnicodeDecodeError, OSError) as exc:
        raise HexError(f"{path.name}: não foi possível ler como texto ({exc})") from None
    mem: dict[int, int] = {}
    base = 0
    eof = False
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if eof:
            raise HexError(f"{path.name}:{n}: dados depois do registro de fim de arquivo")
        if not line.startswith(":"):
            raise HexError(f"{path.name}:{n}: linha HEX inválida (não começa com ':')")
        try:
            b = bytes.fromhex(line[1:])
        except ValueError:
            raise HexError(f"{path.name}:{n}: caracteres não hexadecimais") from None
        if len(b) < 5 or len(b) != b[0] + 5:
            raise HexError(f"{path.name}:{n}: tamanho do registro não confere")
        if (sum(b) & 0xFF) != 0:
            raise HexError(f"{path.name}:{n}: checksum HEX inválido")
        ln, addr, typ = b[0], (b[1] << 8) | b[2], b[3]
        data = b[4:4 + ln]
        if typ == 0x00:
            for i, v in enumerate(data):
                a = base + addr + i
                if a >= FLASH_SIZE:
                    raise HexError(f"{path.name}:{n}: endereço 0x{a:X} além dos 32 KB do ATmega32U4")
                mem[a] = v
        elif typ == 0x01:
            eof = True
        elif typ == 0x02:
            base = ((data[0] << 8) | data[1]) << 4
        elif typ == 0x04:
            base = ((data[0] << 8) | data[1]) << 16
        elif typ in (0x03, 0x05):
            pass                     # start address: irrelevant for flashing
        else:
            raise HexError(f"{path.name}:{n}: tipo de registro 0x{typ:02X} desconhecido")
    if not eof:
        raise HexError(f"{path.name}: falta o registro de fim de arquivo (arquivo incompleto?)")
    if not mem:
        raise HexError(f"{path.name}: não contém dados")
    return mem


def write_hex(mem: dict[int, int], path: Path) -> None:
    """Writes {address: byte} as Intel HEX (addresses up to 64 KB, 16 bytes per line)."""
    lines = []
    addrs = sorted(mem)
    i = 0
    while i < len(addrs):
        start = addrs[i]
        chunk = [mem[start]]
        while (i + len(chunk) < len(addrs) and len(chunk) < 16
               and addrs[i + len(chunk)] == start + len(chunk)
               and (start + len(chunk)) % 16 != 0):
            chunk.append(mem[addrs[i + len(chunk)]])
        rec = bytes([len(chunk), (start >> 8) & 0xFF, start & 0xFF, 0]) + bytes(chunk)
        lines.append(":" + (rec + bytes([(-sum(rec)) & 0xFF])).hex().upper())
        i += len(chunk)
    lines.append(":00000001FF")
    Path(path).write_text("\n".join(lines) + "\n", encoding="ascii")


@dataclass
class HexReport:
    """Result of validating a firmware file."""

    path: Path
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    app_bytes: int = 0             # program bytes (up to the last byte that is not 0xFF)
    has_boot_region: bool = False  # has data at 0x7000+ (will be ignored)
    sha256: str = ""


def validate_firmware(path: Path, allow_boot_region: bool = False) -> HexReport:
    """Validates a file before flashing.

    Errors (they block the write): invalid HEX, no data in the application area,
    a program that does not start with an AVR vector table (JMP or RJMP at
    address 0) and, in a firmware file, data in the bootloader area (0x7000+):
    that means a program larger than 28,672 bytes or a file that includes a
    bootloader, and writing it truncated would leave the program incomplete.

    Args:
        allow_boot_region: True for backups (a read of the whole flash, which
            includes the bootloader on purpose): that part is only ignored, with a
            warning.
    """
    path = Path(path)
    rep = HexReport(path, False)
    try:
        raw = path.read_bytes()
        rep.sha256 = hashlib.sha256(raw).hexdigest()
        mem = read_hex(path)
    except (HexError, OSError) as exc:
        rep.errors.append(str(exc))
        return rep
    app = {a: v for a, v in mem.items() if a < BOOT_START}
    rep.has_boot_region = any(a >= BOOT_START for a in mem)
    boot_data = any(v != 0xFF for a, v in mem.items() if a >= BOOT_START)
    if boot_data and not allow_boot_region:
        rep.errors.append(f"o arquivo tem dados a partir de 0x{BOOT_START:04X} (área do bootloader): "
                          f"o programa passa dos {APP_MAX} bytes disponíveis ou o arquivo inclui um "
                          "bootloader; não será gravado")
    used = [a for a, v in app.items() if v != 0xFF]
    if not used:
        rep.errors.append("não há programa na área do aplicativo (tudo vazio)")
        return rep
    rep.app_bytes = max(used) + 1
    w0 = app.get(0, 0xFF) | (app.get(1, 0xFF) << 8)
    if not (w0 == 0x940C or (w0 & 0xF000) == 0xC000):
        rep.errors.append(f"o endereço 0 não tem a tabela de vetores de um programa AVR (0x{w0:04X})")
    if rep.has_boot_region and allow_boot_region:
        rep.warnings.append("o arquivo tem dados na área do bootloader (0x7000+); essa parte é "
                            "ignorada e o bootloader é preservado")
    rep.ok = not rep.errors
    return rep


def app_region_hex(src: Path, boot_start: int = BOOT_START) -> tuple[Path, int]:
    """Temporary copy with only the application area (< ``boot_start``).

    Returns:
        (path of the temporary file, program bytes)
    """
    mem = read_hex(src)
    app = {a: v for a, v in mem.items() if a < boot_start}
    if not app:
        raise HexError(f"{Path(src).name} não tem dados na área do aplicativo")
    used = max(a for a, v in app.items() if v != 0xFF) + 1 if any(v != 0xFF for v in app.values()) else 0
    tmp = Path(tempfile.gettempdir()) / f"promicro_{os.getpid()}_{Path(src).stem}.hex"
    write_hex(app, tmp)
    return tmp, used
