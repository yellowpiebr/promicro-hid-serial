"""Messages, operation logs and history.

Two message levels:
  * ``step(msg)``: a step in plain language (shown in the interface);
  * ``say(msg)``: a technical detail (command line and log file).

Each operation (``begin``/``end``) writes a full log, including avrdude's
output, and appends a line to the ``history.jsonl`` history.

Data folder: %LOCALAPPDATA%\\ProMicroHIDSerial (or PROMICRO_DATA_DIR).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import threading
import time
from pathlib import Path
from typing import Callable, Optional

_lock = threading.Lock()
_step_handler: Callable[[str], None] = lambda m: None
_say_handler: Callable[[str], None] = lambda m: print(m, flush=True)
_stage_handler: Callable[[str, str], None] = lambda key, status: None
_current: Optional[dict] = None

# Stages of a flash operation, in order (the interface shows each one)
STAGE_KEYS = ["detect", "boot1", "backup", "check", "boot2", "write", "confirm"]


def stages() -> list[tuple[str, str]]:
    """(key, title in the current language) of each stage, in order."""
    from i18n import t
    return [(k, t("stage_" + k)) for k in STAGE_KEYS]


def data_dir() -> Path:
    base = os.environ.get("PROMICRO_DATA_DIR") or os.path.join(
        os.environ.get("LOCALAPPDATA") or str(Path.home()), "ProMicroHIDSerial")
    p = Path(base)
    p.mkdir(parents=True, exist_ok=True)
    return p


def logs_dir() -> Path:
    p = data_dir() / "logs"
    p.mkdir(exist_ok=True)
    return p


def history_file() -> Path:
    return data_dir() / "history.jsonl"


def set_handlers(step: Optional[Callable[[str], None]] = None,
                 say: Optional[Callable[[str], None]] = None,
                 stage: Optional[Callable[[str, str], None]] = None) -> None:
    """Sets where steps, details and stages go (e.g. the interface)."""
    global _step_handler, _say_handler, _stage_handler
    if step is not None:
        _step_handler = step
    if say is not None:
        _say_handler = say
    if stage is not None:
        _stage_handler = stage


def stage(key: str, status: str) -> None:
    """Stage ``key`` (from STAGES) changed: 'run', 'ok', 'fail' or 'skip'."""
    _write("stage", f"{key}={status}")
    _stage_handler(key, status)


def _write(kind: str, msg: str) -> None:
    with _lock:
        if _current is not None:
            stamp = dt.datetime.now().strftime("%H:%M:%S.%f")[:-3]
            with open(_current["log"], "a", encoding="utf-8") as fh:
                for line in str(msg).splitlines() or [""]:
                    fh.write(f"{stamp} {kind} {line}\n")


def step(msg: str) -> None:
    _write("STEP ", msg)
    _step_handler(msg)


def say(msg: str = "") -> None:
    _write("info ", msg)
    _say_handler(msg)


def detail(msg: str) -> None:
    """Log file only (e.g. avrdude's full output)."""
    _write("data ", msg)


def begin(operation: str) -> Path:
    """Starts an operation; returns the path of its log file."""
    global _current
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    log = logs_dir() / f"{stamp}_{operation.replace(' ', '_')}.log"
    n = 1
    while log.exists():
        n += 1
        log = logs_dir() / f"{stamp}_{operation.replace(' ', '_')}_{n}.log"
    with _lock:
        _current = {"op": operation, "log": log, "t0": time.monotonic(),
                    "start": dt.datetime.now().isoformat(timespec="seconds"), "extra": {}}
    log.write_text(f"# {operation} - {_current['start']}\n", encoding="utf-8")
    return log


def annotate(**kw) -> None:
    """Adds data to the current operation's history entry (e.g. the backup)."""
    with _lock:
        if _current is not None:
            _current["extra"].update(kw)


def end(code: int, message: str) -> Optional[dict]:
    """Ends the current operation and writes its history line."""
    global _current
    with _lock:
        cur, _current = _current, None
    if cur is None:
        return None
    entry = {"start": cur["start"], "operation": cur["op"], "code": code, "message": message,
             "seconds": round(time.monotonic() - cur["t0"], 1), "log": str(cur["log"]),
             **cur["extra"]}
    with open(cur["log"], "a", encoding="utf-8") as fh:
        from i18n import t
        fh.write(t("log_result", code=code, message=message) + "\n")
    with open(history_file(), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_history(limit: int = 200, with_log_only: bool = False) -> list[dict]:
    """Latest operations, most recent first.

    With ``with_log_only``, operations whose log file was deleted are left out
    (history.jsonl itself is not changed).
    """
    f = history_file()
    if not f.exists():
        return []
    out = []
    for line in f.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if with_log_only and not (entry.get("log") and Path(entry["log"]).is_file()):
            continue
        out.append(entry)
    return out[::-1][:limit]
