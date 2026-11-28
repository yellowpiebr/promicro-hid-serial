"""Pro Micro HID Serial - abre a interface sem janela de console (duplo clique).

Sem console não há onde mostrar erros: eles vão para "erro.log" nesta pasta e
aparecem numa caixa de mensagem.
"""
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
LOG = os.path.join(HERE, "erro.log")

# pythonw não tem stdout/stderr: qualquer print falharia
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(LOG, "a", encoding="utf-8")


def _fatal(exc_type, exc, tb):
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(text + "\n")
    try:
        from tkinter import messagebox
        messagebox.showerror("Pro Micro HID Serial", f"Erro inesperado (detalhes em erro.log):\n\n{exc}")
    except Exception:  # noqa: BLE001
        pass


sys.excepthook = _fatal


def _verify(out_path: str) -> int:
    """Autoverificação (para testes): recursos embutidos + simulação das duas ações."""
    import subprocess

    import fwflash
    import promicro_gui
    lines = [f"frozen={getattr(sys, 'frozen', False)} res={fwflash.RES}"]
    ok = True
    for hx in [*promicro_gui.HID_HEX.values(), *promicro_gui.CDC_HEX.values()]:
        try:
            _, used = fwflash.app_region_hex(hx)
            lines.append(f"firmware OK: {hx.name} ({used} bytes)")
        except Exception as exc:  # noqa: BLE001
            ok = False
            lines.append(f"firmware FALHA: {hx} ({exc})")
    exe, conf = fwflash.find_avrdude()
    inside = str(fwflash.RES) in exe
    r = subprocess.run([exe, "-?"], capture_output=True, text=True, creationflags=fwflash.NO_WINDOW)
    ver = next((x for x in (r.stdout + r.stderr).splitlines() if "version" in x.lower()), "?")
    ok &= inside and "version" in ver.lower()
    lines.append(f"avrdude embutido={inside}: {ver.strip()}")
    steps = []
    fwflash.step = steps.append
    fwflash.say = lambda m="": None
    for hx, exp in ((promicro_gui.HID_HEX, "hid"), (promicro_gui.CDC_HEX, "cdc")):
        rc = fwflash.flash(hx, yes=True, dry_run=True, expect=exp, backup=False)
        ok &= rc == 0
        lines.append(f"simulação {exp}: rc={rc} | " + " / ".join(steps))
        steps.clear()
    lines.append("RESULTADO: " + ("OK" if ok else "FALHA"))
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return 0 if ok else 1


if "--verificar" in sys.argv:
    sys.exit(_verify(sys.argv[sys.argv.index("--verificar") + 1]))

try:
    import tkinter as tk

    import promicro_gui

    root = tk.Tk()
    root.report_callback_exception = _fatal
    promicro_gui.ProMicroApp(root)
    root.mainloop()
except Exception:  # noqa: BLE001
    _fatal(*sys.exc_info())
