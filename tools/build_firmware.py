"""Compila os firmwares a partir de firmware/src e confere com os .hex do repositório.

    py tools\\build_firmware.py            compila e compara byte a byte (não altera nada)
    py tools\\build_firmware.py --write    compila e grava os .hex em firmware\\

Requisitos (os mesmos usados para gerar os .hex publicados):
    arduino-cli (vem com o Arduino IDE 2) ou no PATH, ou na variável ARDUINO_CLI
    core Arduino AVR Boards 1.8.8:  arduino-cli core install arduino:avr@1.8.8
    biblioteca Keyboard 1.0.7: instalada sozinha numa pasta temporária (precisa de internet
                               na primeira vez, se ainda não estiver no sketchbook)

Compila numa pasta temporária: não altera a instalação do Arduino IDE nem o sketchbook.
Saída: 0 = todos idênticos (ou gravados), 1 = diferença ou erro.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import hexfile  # noqa: E402

SRC = ROOT / "firmware" / "src"
CORE = "arduino:avr@1.8.8"
KEYBOARD = "Keyboard@1.0.7"

# (sketch, FQBN, arquivo publicado)
BUILDS = [
    ("HIDBridge", "hidbridge:avr:promicro:cpu=16MHz", "HIDBridge-2.0.0-hid-16MHz.hex"),
    ("HIDBridge", "hidbridge:avr:promicro:cpu=8MHz", "HIDBridge-2.0.0-hid-8MHz.hex"),
    ("HIDBridge_CDC", "hidbridge:avr:promicro_cdc:cpu=16MHz", "HIDBridge-1.2.0-cdc-16MHz.hex"),
    ("HIDBridge_CDC", "hidbridge:avr:promicro_cdc:cpu=8MHz", "HIDBridge-1.2.0-cdc-8MHz.hex"),
]


def find_cli() -> str:
    cands = [os.environ.get("ARDUINO_CLI", ""), shutil.which("arduino-cli") or ""]
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", "")):
        if base:
            for sub in (r"Programs\Arduino IDE", "Arduino IDE"):
                cands.append(str(Path(base) / sub / r"resources\app\lib\backend\resources\arduino-cli.exe"))
    for c in cands:
        if c and Path(c).is_file():
            return c
    raise SystemExit("arduino-cli não encontrado: instale o Arduino IDE 2 ou defina ARDUINO_CLI.")


def run(cli: str, env: dict, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([cli, *args], env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true", help="grava os .hex compilados em firmware/")
    opt = ap.parse_args()

    cli = find_cli()
    print(f"arduino-cli: {cli}")
    work = Path(tempfile.mkdtemp(prefix="promicro_fw_"))
    try:
        sketchbook = work / "sketchbook"
        shutil.copytree(SRC / "hardware", sketchbook / "hardware")
        env = dict(os.environ, ARDUINO_DIRECTORIES_USER=str(sketchbook))

        cores = run(cli, env, "core", "list")
        if not any(ln.split()[:2] == ["arduino:avr", "1.8.8"] for ln in cores.stdout.splitlines()):
            print(f"Core {CORE} não instalado: {Path(cli).name} core install {CORE}")
            return 1
        r = run(cli, env, "lib", "install", KEYBOARD)
        if r.returncode:
            print(f"Falha ao instalar {KEYBOARD}:\n{r.stdout}{r.stderr}")
            return 1

        ok = True
        for sketch, fqbn, name in BUILDS:
            out = work / "out" / name
            r = run(cli, env, "compile", "--fqbn", fqbn, "--output-dir", str(out), str(SRC / sketch))
            if r.returncode:
                print(f"{name}: FALHA NA COMPILAÇÃO\n{r.stdout[-2000:]}{r.stderr[-2000:]}")
                ok = False
                continue
            built_path = out / f"{sketch}.ino.hex"
            built = hexfile.read_hex(built_path)
            rep = hexfile.validate_firmware(built_path)
            if not rep.ok:
                print(f"{name}: compilado, mas inválido: {rep.errors}")
                ok = False
                continue
            dest = ROOT / "firmware" / name
            if opt.write:
                shutil.copy2(built_path, dest)
                print(f"{name}: gravado ({rep.app_bytes} bytes)")
                continue
            if not dest.exists():
                print(f"{name}: não existe em firmware/ (use --write)")
                ok = False
                continue
            ref = hexfile.read_hex(dest)
            top = max(max(built), max(ref)) + 1
            diff = sum(1 for a in range(top) if built.get(a, 0xFF) != ref.get(a, 0xFF))
            if diff:
                ok = False
            print(f"{name}: {'IDÊNTICO ao compilado' if not diff else f'{diff} bytes DIFERENTES'}"
                  f" ({rep.app_bytes} bytes)")
        print("RESULTADO:", "OK" if ok else "FALHA")
        return 0 if ok else 1
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
