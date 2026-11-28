"""Builds the single "Pro Micro HID Serial.exe" and tests it in an isolated folder.

    py -m pip install pyinstaller
    py tools\\build_exe.py

Bundles: the code, the firmware files (firmware\\*.hex) and the Arduino IDE's
avrdude (with avrdude.conf and its license). The .exe runs on 64-bit Windows 10/11
without Python or the Arduino IDE. Output: dist\\Pro Micro HID Serial.exe
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
NAME = "Pro Micro HID Serial"


def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller is not installed: py -m pip install pyinstaller")
        return 1
    import programmer
    try:
        exe, conf = programmer.find_avrdude()
    except programmer.AvrdudeNotFound as exc:
        print(exc)
        return 1
    av = Path(exe).parents[1]
    lic = av / "LICENSE.txt"
    print(f"avrdude: {exe}")
    work = Path(tempfile.mkdtemp(prefix="promicro_build_"))
    sep = ";"
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
            "--name", NAME, "--distpath", str(ROOT / "dist"), "--workpath", str(work / "build"),
            "--specpath", str(work), "--paths", str(ROOT),
            "--add-data", f"{ROOT / 'firmware' / '*.hex'}{sep}firmware",
            "--add-binary", f"{exe}{sep}avrdude", "--add-data", f"{conf}{sep}avrdude"]
    if lic.exists():
        args += ["--add-data", f"{lic}{sep}avrdude"]
    for m in ("promicro_gui", "fwflash", "backup", "oplog", "programmer", "usbdetect", "winhid",
              "hidproto", "hexfile", "usb_ids", "i18n"):
        args += ["--hidden-import", m]
    args.append(str(ROOT / f"{NAME}.pyw"))
    r = subprocess.run(args)
    shutil.rmtree(work, ignore_errors=True)
    out = ROOT / "dist" / f"{NAME}.exe"
    if r.returncode != 0 or not out.exists():
        print("Could not build the executable.")
        return 1
    # test: the .exe alone in an empty folder, with no access to the source code
    iso = Path(tempfile.mkdtemp(prefix="promicro_exe_test_"))
    shutil.copy2(out, iso)
    rep = iso / "verificacao.txt"
    subprocess.run([str(iso / out.name), "--verificar", str(rep)], cwd=iso, timeout=180)
    text = rep.read_text(encoding="utf-8") if rep.exists() else "no report"
    print(text)
    extras = sorted(p.name for p in iso.iterdir() if p.name not in (out.name, rep.name))
    shutil.rmtree(iso, ignore_errors=True)
    ok = "RESULT: OK" in text and not extras
    print(f"Executable: {out} ({out.stat().st_size / 2**20:.1f} MB)")
    print("Isolated test:", "OK" if ok else f"FAIL (extra files: {extras})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
