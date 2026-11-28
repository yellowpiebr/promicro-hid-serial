"""Pro Micro HID Serial - graphical interface (tkinter, no dependencies).

Shows the connected board and switches the firmware:
  Ativar modo HID    -> USB HID firmware (no CDC / no COM port)
  Ativar modo Serial -> firmware with CDC (COM port)
Every write first makes a checked backup of the flash; backups can be restored
in the Backups tab. The interface text is in Portuguese.

    pyw promicro_gui.py            (or "Pro Micro HID Serial.exe")
    py  promicro_gui.py --autoteste
"""
from __future__ import annotations

import os
import queue
import sys
import threading
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import backup
import fwflash
import oplog
from usb_ids import VENDOR_NAMES

# build per board clock: 16 MHz (Pro Micro 5 V) / 8 MHz (Pro Micro 3.3 V)
HID_HEX = {16: fwflash.FIRMWARE_DIR / "HIDBridge-2.0.0-hid-16MHz.hex",
           8: fwflash.FIRMWARE_DIR / "HIDBridge-2.0.0-hid-8MHz.hex"}
CDC_HEX = {16: fwflash.FIRMWARE_DIR / "HIDBridge-1.2.0-cdc-16MHz.hex",
           8: fwflash.FIRMWARE_DIR / "HIDBridge-1.2.0-cdc-8MHz.hex"}
MHZ_TEXT = {16: "16 MHz (5 V)", 8: "8 MHz (3,3 V)"}
REFRESH_MS = 3000
APP = "Pro Micro HID Serial"

KIND_STYLE = {   # kind -> (mode text, color)
    "hid": ("Modo HID - sem porta COM", "#2e7d32"),
    "cdc": ("Modo Serial (HID + CDC)", "#1565c0"),
    "bootloader": ("Bootloader (modo gravação)", "#ef6c00"),
    None: ("Nenhuma placa reconhecida", "#757575"),
}

RESULT_TEXT = {
    0: "Concluído com sucesso.",
    1: "Cancelado. Nada foi gravado.",
    2: "O arquivo do programa não foi encontrado ou não é um firmware válido.",
    3: "O Arduino não entrou no modo de gravação. Tente de novo marcando 'Reset manual' e "
       "encoste o RST no GND duas vezes quando for pedido.",
    4: "Gravação proibida: não foi possível confirmar uma versão compatível com a frequência "
       "desta placa. Nada foi alterado.",
    5: "Não foi possível gravar ou verificar. " + fwflash.RECOVERY_HINT,
    6: "A gravação foi verificada, mas o Arduino voltou de um jeito diferente do esperado.",
    7: "Há mais de um Arduino conectado. Deixe conectado só o que vai ser gravado e tente de novo.",
    8: "A cópia de segurança falhou, então nada foi gravado. O programa atual continua na placa.",
    9: "A operação demorou demais e foi interrompida. Desconecte e reconecte a placa.",
    10: "O chip da placa não é um ATmega32U4. Nada foi gravado.",
    11: "O backup não é compatível com a placa conectada. Nada foi alterado.",
    12: "A placa foi desconectada ou parou de responder durante a operação. " + fwflash.RECOVERY_HINT,
    13: "A ferramenta de gravação (avrdude) não foi encontrada.",
}
ICON = {"wait": "○", "run": "●", "ok": "✓", "fail": "✗", "skip": "–"}
ICON_COLOR = {"wait": "#9e9e9e", "run": "#1565c0", "ok": "#2e7d32", "fail": "#c62828", "skip": "#9e9e9e"}


class ProMicroApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.q: "queue.Queue[tuple]" = queue.Queue()
        self.busy = False
        self.cancel_token = None
        self.state: dict = {"kind": None, "label": "verificando..."}
        self._refreshing = False
        self._closing = False
        # plain steps -> session log; technical details -> log file only
        oplog.set_handlers(step=self._say, say=lambda msg="": None,
                           stage=lambda k, s: self.q.put(("stage", k, s)))

        root.title(APP)
        root.geometry("760x600")
        root.resizable(False, False)
        style = ttk.Style(root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Title.TLabel", font=("Segoe UI", 16, "bold"))
        style.configure("Sub.TLabel", foreground="#555")
        style.configure("Big.TButton", font=("Segoe UI", 10, "bold"), padding=(10, 6))
        style.configure("Card.TLabelframe.Label", font=("Segoe UI", 10, "bold"))

        main = ttk.Frame(root, padding=(12, 8, 12, 10))
        main.pack(fill="both", expand=True)
        ttk.Label(main, text=APP, style="Title.TLabel").pack(anchor="w", pady=(0, 6))
        self.nb = ttk.Notebook(main)
        self.nb.pack(fill="both", expand=True)
        self._build_board_tab()
        self._build_backups_tab()
        self._build_history_tab()
        self._build_log_tab()

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(100, self._pump)
        self.root.after(200, self.light_refresh)
        self.root.after(400, self.reload_backups)
        self.root.after(500, self.reload_history)

    # ------------------------------------------------------------ tabs
    def _build_board_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=10)
        self.nb.add(tab, text="Placa")
        box = ttk.LabelFrame(tab, text="Placa agora", padding=10, style="Card.TLabelframe")
        box.pack(fill="x")
        top = ttk.Frame(box)
        top.pack(fill="x")
        self.badge = tk.Canvas(top, width=18, height=18, highlightthickness=0)
        self.badge.pack(side="left", padx=(0, 8))
        self.dot = self.badge.create_oval(2, 2, 16, 16, fill="#757575", outline="")
        self.l_mode = ttk.Label(top, text="verificando...", font=("Segoe UI", 11, "bold"))
        self.l_mode.pack(side="left")
        self.b_refresh = ttk.Button(top, text="Consultar placa", command=self.full_refresh)
        self.b_refresh.pack(side="right")
        grid = ttk.Frame(box)
        grid.pack(fill="x", pady=(8, 0))
        self.info = {}
        fields = [("firmware", "Firmware"), ("usb", "VID:PID"), ("manufacturer", "Fabricante"),
                  ("product", "Produto"), ("serial", "Nº de série"), ("mhz", "Frequência"),
                  ("interfaces", "Interfaces"), ("connection", "Conexão")]
        for i, (key, title) in enumerate(fields):
            r, c = divmod(i, 2)
            ttk.Label(grid, text=title + ":", style="Sub.TLabel").grid(row=r, column=c * 2, sticky="w", padx=(0, 6))
            lbl = ttk.Label(grid, text="—", wraplength=250)
            lbl.grid(row=r, column=c * 2 + 1, sticky="w", padx=(0, 18))
            self.info[key] = lbl

        acts = ttk.Frame(tab)
        acts.pack(fill="x", pady=8)
        self.b_hid = ttk.Button(acts, text="Ativar modo HID", style="Big.TButton", command=self.do_hid)
        self.b_hid.pack(side="left")
        self.b_restore = ttk.Button(acts, text="Ativar modo Serial", style="Big.TButton",
                                    command=self.do_restore)
        self.b_restore.pack(side="left", padx=8)
        self.b_cancel = ttk.Button(acts, text="Cancelar", command=self.do_cancel, state="disabled")
        self.b_cancel.pack(side="right")
        opt = ttk.Frame(tab)
        opt.pack(fill="x")
        self.v_manual = tk.BooleanVar(value=False)
        self.v_sim = tk.BooleanVar(value=False)
        ttk.Checkbutton(opt, text="Reset manual (RST no GND)", variable=self.v_manual).pack(side="left")
        ttk.Checkbutton(opt, text="Só simular (não grava)", variable=self.v_sim).pack(side="left", padx=12)
        ttk.Label(opt, text="Backup automático antes de gravar: sempre", style="Sub.TLabel").pack(side="right")

        self.banner = tk.Label(tab, text="⚠  Dê DOIS toques rápidos de RST no GND do Pro Micro AGORA",
                               bg="#fff3cd", fg="#7a4f01", font=("Segoe UI", 11, "bold"), pady=6)
        self.stages_box = ttk.LabelFrame(tab, text="Etapas", padding=(10, 6), style="Card.TLabelframe")
        self.stages_box.pack(fill="x", pady=(8, 0))
        self.stage_lbl = {}
        for i, (key, title) in enumerate(oplog.STAGES):
            r, c = divmod(i, 2)
            lbl = tk.Label(self.stages_box, text=f"{ICON['wait']}  {title}", anchor="w",
                           fg=ICON_COLOR["wait"], font=("Segoe UI", 9))
            lbl.grid(row=r, column=c, sticky="w", padx=(0, 30))
            self.stage_lbl[key] = (lbl, title)
        self.bar = ttk.Progressbar(tab, mode="determinate", maximum=len(oplog.STAGES), value=0)
        self.bar.pack(fill="x", pady=(8, 2))
        self.l_last = ttk.Label(tab, text="", style="Sub.TLabel", wraplength=720)
        self.l_last.pack(anchor="w")

    def _build_backups_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=10)
        self.nb.add(tab, text="Backups")
        ttk.Label(tab, text="Cópias da flash feitas antes de cada gravação. O bootloader nunca é "
                            "restaurado (a área dele é ignorada).", style="Sub.TLabel").pack(anchor="w")
        cols = ("data", "firmware", "mhz", "tamanho", "situacao")
        self.tv_bk = ttk.Treeview(tab, columns=cols, show="headings", height=12, selectmode="browse")
        for c, t, w in zip(cols, ("Data", "Programa salvo", "MHz", "Programa", "Situação"),
                           (130, 260, 50, 80, 180)):
            self.tv_bk.heading(c, text=t)
            self.tv_bk.column(c, width=w, anchor="w")
        self.tv_bk.pack(fill="both", expand=True, pady=6)
        self.tv_bk.bind("<<TreeviewSelect>>", lambda e: self._show_backup_details())
        self.l_bk = ttk.Label(tab, text="", style="Sub.TLabel", wraplength=720)
        self.l_bk.pack(anchor="w")
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(6, 0))
        self.b_bk_restore = ttk.Button(row, text="Restaurar backup selecionado", command=self.do_restore_backup)
        self.b_bk_restore.pack(side="left")
        ttk.Button(row, text="Verificar de novo", command=self.reload_backups).pack(side="left", padx=6)
        ttk.Button(row, text="Abrir pasta", command=lambda: os.startfile(backup.backups_dir())).pack(side="right")
        self.backups: list = []

    def _build_history_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=10)
        self.nb.add(tab, text="Histórico")
        cols = ("inicio", "operacao", "resultado", "duracao")
        self.tv_hist = ttk.Treeview(tab, columns=cols, show="headings", height=14, selectmode="browse")
        for c, t, w in zip(cols, ("Início", "Operação", "Resultado", "Duração"), (140, 170, 330, 70)):
            self.tv_hist.heading(c, text=t)
            self.tv_hist.column(c, width=w, anchor="w")
        self.tv_hist.pack(fill="both", expand=True, pady=(0, 6))
        self.tv_hist.bind("<Double-1>", lambda e: self.view_log())
        row = ttk.Frame(tab)
        row.pack(fill="x")
        ttk.Button(row, text="Ver log completo", command=self.view_log).pack(side="left")
        ttk.Button(row, text="Atualizar", command=self.reload_history).pack(side="left", padx=6)
        ttk.Button(row, text="Abrir pasta dos logs", command=lambda: os.startfile(oplog.logs_dir())).pack(side="right")
        self.history: list = []

    def _build_log_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=10)
        self.nb.add(tab, text="Registro")
        self.log = ScrolledText(tab, font=("Consolas", 9), state="disabled", background="#fbfbfb")
        self.log.pack(fill="both", expand=True)
        ttk.Button(tab, text="Limpar registro", command=self.clear_log).pack(anchor="e", pady=(6, 0))

    # ------------------------------------------------------------ session log
    def _say(self, msg: str = "") -> None:      # called from any thread
        self.q.put(("log", str(msg)))

    def _append(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")
        t = text.strip()
        if t and not t.startswith("—"):
            self.l_last.configure(text=t)
        if "RST no GND" in t:
            self.banner.pack(fill="x", pady=(8, 0), before=self.stages_box)
        elif t.startswith(("Arduino pronto", "Salvando", "Gravando", "Cópia")):
            self.banner.pack_forget()

    def clear_log(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _pump(self) -> None:
        try:
            while True:
                kind, *rest = self.q.get_nowait()
                if kind == "log":
                    self._append(rest[0])
                elif kind == "state":
                    self._show_state(rest[0])
                elif kind == "stage":
                    self._show_stage(*rest)
                elif kind == "done":
                    self._finished(*rest)
        except queue.Empty:
            pass
        if not self._closing:
            self.root.after(80, self._pump)

    # ------------------------------------------------------------ stages
    def _reset_stages(self) -> None:
        for lbl, title in self.stage_lbl.values():
            lbl.configure(text=f"{ICON['wait']}  {title}", fg=ICON_COLOR["wait"])
        self.bar.configure(value=0)

    def _show_stage(self, key: str, status: str) -> None:
        if key not in self.stage_lbl:
            return
        lbl, title = self.stage_lbl[key]
        lbl.configure(text=f"{ICON[status]}  {title}", fg=ICON_COLOR[status])
        if key == "write" and status == "run":
            self.b_cancel.configure(state="disabled")      # the write is never interrupted
        done = sum(1 for k, (l, _) in self.stage_lbl.items()
                   if l.cget("text")[0] in (ICON["ok"], ICON["skip"]))
        self.bar.configure(value=done)

    # ------------------------------------------------------------ board state
    def _show_state(self, st: dict) -> None:
        self.state = st
        self._refreshing = False
        kind = st.get("kind")
        mode, color = KIND_STYLE.get(kind, KIND_STYLE[None])
        if st.get("count", 0) > 1:
            mode += f"  ·  ⚠ {st['count']} placas conectadas"
        self.badge.itemconfigure(self.dot, fill=color)
        self.l_mode.configure(text=mode, foreground=color)
        vp = st.get("vidpid")
        vendor = VENDOR_NAMES.get(vp[0], "") if vp else ""
        values = {
            "firmware": st.get("version") or ("—" if not kind else st.get("label", "—")),
            "usb": f"{vp[0]:04X}:{vp[1]:04X}" + (f" ({vendor})" if vendor else "") if vp else "—",
            "manufacturer": st.get("manufacturer") or ("não informado pelo Windows" if kind == "cdc" else "—"),
            "product": st.get("product") or "—",
            "serial": st.get("serial") or "—",
            "mhz": MHZ_TEXT.get(st.get("mhz"), "ainda não identificada" if kind else "—"),
            "interfaces": ", ".join(st.get("interfaces") or []) or "—",
            "connection": ("conectada" + (f" · porta {st['port']}" if st.get("port") else "")) if kind else
                          "nenhuma placa compatível encontrada",
        }
        for k, v in values.items():
            self.info[k].configure(text=v)

    def _detect(self, query: bool) -> None:
        def job():
            try:
                st = fwflash.detect_board(query=query)
            except Exception as exc:  # noqa: BLE001
                st = {"kind": None, "label": f"erro na detecção: {exc}"}
            self.q.put(("state", st))
        self._refreshing = True
        threading.Thread(target=job, daemon=True).start()

    def light_refresh(self) -> None:
        """Light periodic query: does not open the COM port or send commands."""
        if not self.busy and not self._refreshing and not self._closing:
            self._detect(query=False)
        if not self._closing:
            self.root.after(REFRESH_MS, self.light_refresh)

    def full_refresh(self) -> None:
        if self.busy:
            return
        self.l_mode.configure(text="consultando...")
        self._detect(query=True)

    # ------------------------------------------------------------ backups and history
    def reload_backups(self) -> None:
        def job():
            items = backup.list_backups()
            self.root.after(0, lambda: self._fill_backups(items))
        threading.Thread(target=job, daemon=True).start()

    def _fill_backups(self, items: list) -> None:
        self.backups = items
        self.tv_bk.delete(*self.tv_bk.get_children())
        for i, c in enumerate(items):
            m = c.meta
            when = m.get("created", c.path.stem[:15]).replace("T", " ")
            prog = m.get("board", {}).get("version") or m.get("board", {}).get("label") or c.path.name
            size = f"{m.get('app_bytes', 0)} B" if m else "?"
            sit = "íntegro" if c.restorable else ("íntegro, sem programa" if c.ok else "com problema")
            self.tv_bk.insert("", "end", iid=str(i), values=(when, prog, m.get("mhz", "?"), size, sit))
        self.l_bk.configure(text=f"{len(items)} backup(s) em {backup.backups_dir()}")

    def _selected_backup(self):
        sel = self.tv_bk.selection()
        return self.backups[int(sel[0])] if sel else None

    def _show_backup_details(self) -> None:
        c = self._selected_backup()
        if not c:
            return
        b = c.meta.get("board", {})
        txt = (f"{c.path.name} · placa: {b.get('label', '?')} · USB {b.get('vidpid', '?')}"
               f" · nº {b.get('serial') or '?'} · SHA-256 {c.meta.get('sha256', '?')[:12]}…")
        if c.problems:
            txt += " · " + "; ".join(c.problems)
        self.l_bk.configure(text=txt)

    def reload_history(self) -> None:
        self.history = oplog.read_history()
        self.tv_hist.delete(*self.tv_hist.get_children())
        for i, h in enumerate(self.history):
            res = RESULT_TEXT.get(h.get("code"), h.get("message", ""))
            self.tv_hist.insert("", "end", iid=str(i), values=(
                h.get("start", "").replace("T", " "), h.get("operation", ""),
                ("✓ " if h.get("code") == 0 else "✗ ") + res, f"{h.get('seconds', 0)} s"))

    def view_log(self) -> None:
        sel = self.tv_hist.selection()
        if not sel:
            messagebox.showinfo(APP, "Escolha uma operação na lista.", parent=self.root)
            return
        path = Path(self.history[int(sel[0])].get("log", ""))
        win = tk.Toplevel(self.root)
        win.title(f"Log - {path.name}")
        win.geometry("820x480")
        t = ScrolledText(win, font=("Consolas", 9))
        t.pack(fill="both", expand=True)
        try:
            t.insert("1.0", path.read_text(encoding="utf-8"))
        except OSError as exc:
            t.insert("1.0", f"Não foi possível abrir o log: {exc}")
        t.configure(state="disabled")

    # ------------------------------------------------------------ operations
    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        for b in (self.b_hid, self.b_restore, self.b_refresh, self.b_bk_restore):
            b.configure(state="disabled" if busy else "normal")
        self.b_cancel.configure(state="normal" if busy else "disabled")
        if not busy:
            self.banner.pack_forget()

    def _start(self, title: str, work, confirm_text: str) -> None:
        # a board query still in progress must not run at the same time as the write
        if self._refreshing:
            self.root.after(150, lambda: self._start(title, work, confirm_text))
            return
        sim = self.v_sim.get()
        if not sim:
            ok = messagebox.askyesno(APP, f"{title}\n\n{confirm_text}\n\nAntes de gravar, a flash "
                                     "atual será salva e conferida.\nNão desconecte a placa durante "
                                     "o processo.\n\nContinuar?", icon="warning", parent=self.root)
            if not ok:
                return
        self._set_busy(True)
        self._reset_stages()
        self.nb.select(0)
        self._append(f"\n— {title}{' (simulação)' if sim else ''} —")
        method = "manual" if self.v_manual.get() else "auto"
        self.cancel_token = fwflash.CancelToken()
        token = self.cancel_token

        def job():
            oplog.begin(title + (" (simulação)" if sim else ""))
            try:
                rc = work(method=method, dry_run=sim, cancel=token)
            except Exception:  # noqa: BLE001
                oplog.detail(traceback.format_exc())
                oplog.step("Ocorreu um erro inesperado. Os detalhes estão no log desta operação "
                           "(aba Histórico).")
                rc = 5
            oplog.end(rc, RESULT_TEXT.get(rc, ""))
            self.q.put(("done", rc, sim, title))
        threading.Thread(target=job, daemon=True).start()

    def _freq_text(self) -> str:
        mhz = self.state.get("mhz")
        if mhz == 8:
            return "⚠ Placa de 3,3 V (8 MHz) identificada.\nSerá gravada a versão de 8 MHz, própria para esta placa."
        if mhz == 16:
            return "Placa de 5 V (16 MHz) identificada."
        return ("A frequência da placa (16 ou 8 MHz) ainda não foi identificada: ela será confirmada "
                "antes de gravar, e a versão certa será escolhida. Se não for possível confirmar, a "
                "gravação será cancelada.")

    def _finished(self, rc: int, sim: bool, title: str) -> None:
        self._set_busy(False)
        self.cancel_token = None
        self.full_refresh()
        self.reload_backups()
        self.reload_history()
        msg = RESULT_TEXT.get(rc, "Não foi possível concluir.")
        if not sim:
            (messagebox.showinfo if rc == 0 else messagebox.showerror)(APP, f"{title}\n\n{msg}", parent=self.root)

    def do_hid(self) -> None:
        self._start("Ativar modo HID", lambda **kw: fwflash.flash(HID_HEX, expect="hid", **kw),
                    self._freq_text())

    def do_restore(self) -> None:
        self._start("Ativar modo Serial", lambda **kw: fwflash.flash(CDC_HEX, expect="cdc", **kw),
                    self._freq_text())

    def do_restore_backup(self) -> None:
        c = self._selected_backup()
        if not c:
            messagebox.showinfo(APP, "Escolha um backup na lista.", parent=self.root)
            return
        errors, warnings = backup.check_restore(c, self.state)
        if errors:
            messagebox.showerror(APP, "Este backup não pode ser restaurado nesta placa:\n\n- "
                                 + "\n- ".join(errors), parent=self.root)
            return
        b = c.meta.get("board", {})
        text = (f"Restaurar: {b.get('label') or c.path.name}\nFeito em: {c.meta.get('created', '?')}\n"
                f"Frequência: {c.meta.get('mhz')} MHz")
        if warnings:
            text += "\n\nAtenção:\n- " + "\n- ".join(warnings)
        self._start("Restaurar backup", lambda **kw: fwflash.restore(c.path, **kw), text)

    def do_cancel(self) -> None:
        if self.cancel_token is not None:
            self.cancel_token.cancel()
            self._append("Cancelando... (a operação para na próxima etapa segura)")
            self.b_cancel.configure(state="disabled")

    def on_close(self) -> None:
        if self.busy:
            messagebox.showwarning(APP, "Há uma gravação em andamento. Aguarde terminar para não "
                                   "deixar a placa no meio da gravação.", parent=self.root)
            return
        self._closing = True
        self.root.destroy()


def autotest() -> int:
    """Opens the window, queries the board and simulates both actions (nothing is written)."""
    import tempfile
    os.environ.setdefault("PROMICRO_DATA_DIR", tempfile.mkdtemp(prefix="promicro_autoteste_"))
    root = tk.Tk()
    app = ProMicroApp(root)
    out = []
    orig = app._append

    def capture(text):
        out.append(text)
        orig(text)
    app._append = capture
    steps = [lambda: app.full_refresh(),
             lambda: (app.v_sim.set(True), app.do_hid()),
             lambda: app.do_restore(),
             lambda: root.after(0, root.destroy)]

    def next_step():
        if app.busy or app._refreshing:
            root.after(200, next_step)
            return
        if steps:
            steps.pop(0)()
            root.after(800, next_step)
    root.after(1500, next_step)
    root.mainloop()
    print("estado:", app.state.get("label"))
    print("\n".join(out))
    return 0 if sum("Simulação concluída" in x for x in out) == 2 else 1


if __name__ == "__main__":
    if "--autoteste" in sys.argv:
        sys.exit(autotest())
    root = tk.Tk()
    ProMicroApp(root)
    root.mainloop()
