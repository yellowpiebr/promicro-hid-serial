"""Pro Micro HID Serial - opens the interface without a console window (double-click).

Without a console there is nowhere to show errors: they appear in a message box
and are written to "erro.log" in the program folder (the file is only created if
there is an error).
"""
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
# Program folder: the .exe's (when packaged) or this file's. In the .exe, HERE is
# the internal temporary folder, which is deleted on exit.
APP_DIR = (os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False)
           else HERE)
LOG = os.path.join(APP_DIR, "erro.log")

_VERIFY_OUT = None
if "--verificar" in sys.argv:
    _i = sys.argv.index("--verificar")
    _name = sys.argv[_i + 1] if _i + 1 < len(sys.argv) else "verificacao.txt"
    _VERIFY_OUT = os.path.abspath(_name)      # resolved before changing folder

os.chdir(HERE)
sys.path.insert(0, HERE)


class _LazyLog:
    """stderr that only creates erro.log when something is actually written."""

    def write(self, s):
        if s:
            with open(LOG, "a", encoding="utf-8") as fh:
                fh.write(s)
        return len(s)

    def flush(self):
        pass


# pythonw has no stdout/stderr: any print would fail
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = _LazyLog()


def _fatal(exc_type, exc, tb):
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(text + "\n")
    try:
        from tkinter import messagebox

        from i18n import t
        messagebox.showerror("Pro Micro HID Serial", t("fatal_error", err=exc))
    except Exception:  # noqa: BLE001
        pass


sys.excepthook = _fatal


def _verify(out_path: str) -> int:
    """Self-check (for tests): bundled resources + simulation of both actions in both languages."""
    import subprocess

    import fwflash
    import i18n
    import oplog
    import promicro_gui
    lines = [f"frozen={getattr(sys, 'frozen', False)} res={fwflash.RES}"]
    ok = True
    for hx in [*promicro_gui.HID_HEX.values(), *promicro_gui.CDC_HEX.values()]:
        try:
            _, used = fwflash.app_region_hex(hx)
            lines.append(f"firmware OK: {hx.name} ({used} bytes)")
        except Exception as exc:  # noqa: BLE001
            ok = False
            lines.append(f"firmware FAIL: {hx} ({exc})")
    exe, conf = fwflash.find_avrdude()
    inside = str(fwflash.RES) in exe
    r = subprocess.run([exe, "-?"], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", creationflags=fwflash.NO_WINDOW)
    ver = next((x for x in ((r.stdout or "") + (r.stderr or "")).splitlines()
                if "version" in x.lower()), "?")
    ok &= inside and "version" in ver.lower()
    lines.append(f"bundled avrdude={inside}: {ver.strip()}")
    steps = []
    oplog.set_handlers(step=steps.append, say=lambda m="": None)
    for lang in i18n.LANGUAGES:
        i18n.set_language(lang)
        for hx, exp in ((promicro_gui.HID_HEX, "hid"), (promicro_gui.CDC_HEX, "cdc")):
            rc = fwflash.flash(hx, dry_run=True, expect=exp)
            ok &= rc == 0 and i18n.t("sim_done") in steps
            lines.append(f"simulation {exp} [{lang}]: rc={rc} | " + " / ".join(steps))
            steps.clear()
    lines.append("RESULT: " + ("OK" if ok else "FAIL"))
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return 0 if ok else 1


if _VERIFY_OUT:
    sys.exit(_verify(_VERIFY_OUT))

try:
    import tkinter as tk

    import promicro_gui

    root = tk.Tk()
    root.report_callback_exception = _fatal
    promicro_gui.ProMicroApp(root)
    root.mainloop()
except Exception:  # noqa: BLE001
    _fatal(*sys.exc_info())
