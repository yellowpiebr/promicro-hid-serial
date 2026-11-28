"""Mensagens, logs de operação e histórico.

Dois níveis de mensagem:
  * ``step(msg)``: passo em linguagem simples (mostrado na interface);
  * ``say(msg)``: detalhe técnico (linha de comando e arquivo de log).

Cada operação (``begin``/``end``) grava um log completo, incluindo a saída do
avrdude, e acrescenta uma linha ao histórico ``history.jsonl``.

Pasta de dados: %LOCALAPPDATA%\\ProMicroHIDSerial (ou PROMICRO_DATA_DIR).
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

# Etapas de uma gravação, na ordem (a interface mostra cada uma)
STAGES = [("detect", "Identificar a placa"), ("boot1", "Entrar no modo de gravação"),
          ("backup", "Salvar cópia do programa atual"), ("check", "Conferir a cópia"),
          ("boot2", "Entrar de novo no modo de gravação"), ("write", "Gravar e verificar"),
          ("confirm", "Confirmar o novo modo")]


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
    """Define para onde vão os passos, os detalhes e as etapas (ex.: a interface)."""
    global _step_handler, _say_handler, _stage_handler
    if step is not None:
        _step_handler = step
    if say is not None:
        _say_handler = say
    if stage is not None:
        _stage_handler = stage


def stage(key: str, status: str) -> None:
    """Etapa ``key`` (de STAGES) mudou: 'run', 'ok', 'fail' ou 'skip'."""
    _write("etapa", f"{key}={status}")
    _stage_handler(key, status)


def _write(kind: str, msg: str) -> None:
    with _lock:
        if _current is not None:
            stamp = dt.datetime.now().strftime("%H:%M:%S.%f")[:-3]
            with open(_current["log"], "a", encoding="utf-8") as fh:
                for line in str(msg).splitlines() or [""]:
                    fh.write(f"{stamp} {kind} {line}\n")


def step(msg: str) -> None:
    _write("PASSO", msg)
    _step_handler(msg)


def say(msg: str = "") -> None:
    _write("info ", msg)
    _say_handler(msg)


def detail(msg: str) -> None:
    """Só no arquivo de log (ex.: saída completa do avrdude)."""
    _write("dados", msg)


def begin(operation: str) -> Path:
    """Inicia uma operação; devolve o caminho do arquivo de log."""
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
    """Acrescenta dados ao registro do histórico da operação atual (ex.: backup)."""
    with _lock:
        if _current is not None:
            _current["extra"].update(kw)


def end(code: int, message: str) -> Optional[dict]:
    """Encerra a operação atual e grava a linha do histórico."""
    global _current
    with _lock:
        cur, _current = _current, None
    if cur is None:
        return None
    entry = {"start": cur["start"], "operation": cur["op"], "code": code, "message": message,
             "seconds": round(time.monotonic() - cur["t0"], 1), "log": str(cur["log"]),
             **cur["extra"]}
    with open(cur["log"], "a", encoding="utf-8") as fh:
        fh.write(f"# resultado: código {code} - {message}\n")
    with open(history_file(), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_history(limit: int = 200) -> list[dict]:
    """Últimas operações, da mais recente para a mais antiga."""
    f = history_file()
    if not f.exists():
        return []
    out = []
    for line in f.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out[::-1][:limit]
