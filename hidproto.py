"""Control protocol of the HIDBridge 2.x firmware (protocol version 2).

Full specification: docs/PROTOCOL.md. This module implements only what the
program uses (VERSION, USB and BOOT) and does NOT change the protocol: the
format is the same as in the firmware and other client programs.

Feature Report ID 1, 64 bytes (including the Report ID), both directions:
    [0] ID=1  [1] version=2  [2] command  [3] subcommand  [4-5] sequence (LE)
    [6] status  [7] data length  [8-62] data  [63] CRC-8 (poly 0x07) of [1..62]
"""
from __future__ import annotations

import os
import struct
import time
from typing import Optional

import winhid

REPORT_ID = 1
PROTO_VERSION = 2
REPORT_LEN = 64
DATA_MAX = 55

CMD_PING, CMD_STAT, CMD_USB, CMD_VERSION = 0x01, 0x02, 0x03, 0x04
CMD_RESET, CMD_CONFIG, CMD_KEY, CMD_MOUSE = 0x05, 0x06, 0x10, 0x20
CMD_BOOT, CMD_EMERGENCY = 0x7E, 0x7F

ST_NONE, ST_QUEUED, ST_BUSY, ST_OK = 0x00, 0x01, 0x02, 0x03
STATUS_NAMES = {0x10: "BADARGS", 0x11: "UNKNOWN", 0x12: "ABORTED", 0x13: "SAFEMODE",
                0x14: "KEYFULL", 0x15: "BADCRC", 0x16: "BADVERSION"}


class HidProtocolError(Exception):
    """Communication failure or error status from the firmware."""


def crc8(data: bytes) -> int:
    """CRC-8, polynomial 0x07, initial value 0 (CRC-8/SMBUS)."""
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def build_request(cmd: int, sub: int = 0, data: bytes = b"", seq: Optional[int] = None) -> tuple[bytes, int]:
    """Builds the Feature Report for a command. Returns (report, sequence)."""
    if len(data) > DATA_MAX:
        raise ValueError(f"dados demais ({len(data)} > {DATA_MAX})")
    seq = seq if seq is not None else (int.from_bytes(os.urandom(2), "little") or 1)
    r = bytearray(REPORT_LEN)
    r[0:8] = bytes([REPORT_ID, PROTO_VERSION, cmd, sub]) + struct.pack("<H", seq) + bytes([0, len(data)])
    r[8:8 + len(data)] = data
    r[63] = crc8(bytes(r[1:63]))
    return bytes(r), seq


def parse_response(raw: bytes) -> Optional[dict]:
    """Parses a response; None if the report is invalid (length/ID/CRC)."""
    if not raw or len(raw) < REPORT_LEN or raw[0] != REPORT_ID or crc8(raw[1:63]) != raw[63]:
        return None
    return {"version": raw[1], "cmd": raw[2], "sub": raw[3],
            "seq": struct.unpack_from("<H", raw, 4)[0], "status": raw[6],
            "data": raw[8:8 + min(raw[7], DATA_MAX)]}


def command(path: str, cmd: int, sub: int = 0, data: bytes = b"", timeout: float = 2.0) -> str:
    """Sends a command and waits for the final response. Returns the OK text.

    Raises:
        HidProtocolError: the device did not open, SET/GET failed, error status,
            different protocol version or timeout.
    """
    h = winhid.open_path(path)
    if h is None:
        raise HidProtocolError("não foi possível abrir o canal HID da placa")
    try:
        report, seq = build_request(cmd, sub, data)
        if not winhid.set_feature(h, report):
            raise HidProtocolError("a placa não aceitou o comando (SET_FEATURE falhou)")
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            raw = winhid.get_feature(h, REPORT_ID, REPORT_LEN)
            if raw is None:
                raise HidProtocolError("a placa não respondeu (GET_FEATURE falhou)")
            r = parse_response(raw)
            if r and r["seq"] == seq and r["cmd"] == cmd:
                if r["version"] != PROTO_VERSION:
                    raise HidProtocolError(f"versão de protocolo diferente ({r['version']})")
                if r["status"] == ST_OK:
                    return r["data"].decode("ascii", "replace")
                if r["status"] >= 0x10:
                    raise HidProtocolError(STATUS_NAMES.get(r["status"], f"status 0x{r['status']:02X}"))
            time.sleep(0.002)
        raise HidProtocolError("tempo esgotado esperando a resposta da placa")
    finally:
        winhid.close(h)


def try_command(path: str, cmd: int, sub: int = 0, data: bytes = b"", timeout: float = 2.0) -> Optional[str]:
    """Like ``command``, but returns None on error."""
    try:
        return command(path, cmd, sub, data, timeout)
    except HidProtocolError:
        return None
