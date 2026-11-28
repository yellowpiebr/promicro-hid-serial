"""Pro Micro HID Serial - graphical interface (tkinter, no dependencies).

Shows the connected board and switches the firmware:
  HID mode    -> USB HID firmware (no CDC / no COM port)
  Serial mode -> firmware with CDC (COM port)
Every write first makes a checked backup of the flash; backups can be restored
in the Backups tab. The interface is in Brazilian Portuguese or English (i18n),
selectable in the window; the choice is remembered.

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
from tkinter import font as tkfont
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import backup
import fwflash
import i18n
import oplog
from i18n import t
from usb_ids import FIRMWARE_VID, VENDOR_NAMES

# build per board clock: 16 MHz (Pro Micro 5 V) / 8 MHz (Pro Micro 3.3 V)
HID_HEX = {16: fwflash.FIRMWARE_DIR / "HIDBridge-2.0.0-hid-16MHz.hex",
           8: fwflash.FIRMWARE_DIR / "HIDBridge-2.0.0-hid-8MHz.hex"}
CDC_HEX = {16: fwflash.FIRMWARE_DIR / "HIDBridge-1.2.0-cdc-16MHz.hex",
           8: fwflash.FIRMWARE_DIR / "HIDBridge-1.2.0-cdc-8MHz.hex"}
REFRESH_MS = 3000
APP = "Pro Micro HID Serial"
WIDTH = 760

KIND_STYLE = {   # kind -> (mode text key, color)
    "hid": ("mode_hid", "#2e7d32"),
    "cdc": ("mode_cdc", "#1565c0"),
    "bootloader": ("mode_bootloader", "#ef6c00"),
    None: ("mode_none", "#757575"),
}
ICON = {"wait": "○", "run": "●", "ok": "✓", "fail": "✗", "skip": "–"}
ICON_COLOR = {"wait": "#9e9e9e", "run": "#1565c0", "ok": "#2e7d32", "fail": "#c62828", "skip": "#9e9e9e"}


def mhz_text(mhz) -> str:
    return {16: t("mhz_16"), 8: t("mhz_8")}.get(mhz, "")


def result_text(code) -> str:
    """Message for a result code (fwflash.OK ... fwflash.NO_AVRDUDE), in the current language."""
    if code in (5, 12):
        return t(f"res_{code}") + fwflash.recovery_hint()
    return t(f"res_{code}") if f"res_{code}" in i18n.MESSAGES else t("res_unknown")


class ProMicroApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.q: "queue.Queue[tuple]" = queue.Queue()
        self.busy = False
        self.cancel_token = None
        self.state: dict = {"kind": None, "label": ""}
        self._refreshing = False
        self._closing = False
        self._status_is_hint = True      # status line shows guidance until an operation runs
        self.backups: list = []
        self.history: list = []
        # plain steps -> session log; technical details -> log file only
        oplog.set_handlers(step=self._say, say=lambda msg="": None,
                           stage=lambda k, s: self.q.put(("stage", k, s)))

        root.title(APP)
        root.geometry(f"{WIDTH}x500")
        root.resizable(False, False)
        style = ttk.Style(root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Title.TLabel", font=("Segoe UI", 16, "bold"))
        style.configure("Sub.TLabel", foreground="#555")
        style.configure("Big.TButton", font=("Segoe UI", 10, "bold"), padding=(10, 6))
        style.configure("Card.TLabelframe.Label", font=("Segoe UI", 10, "bold"))
        self.v_manual = tk.BooleanVar(value=False)
        self.v_sim = tk.BooleanVar(value=False)
        self._build_ui()
        self._fit_height()

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(100, self._pump)
        self.root.after(200, self.light_refresh)
        self.root.after(400, self.reload_backups)
        self.root.after(500, self.reload_history)

    # ------------------------------------------------------------ window
    def _build_ui(self) -> None:
        self.main = ttk.Frame(self.root, padding=(12, 8, 12, 10))
        self.main.pack(fill="both", expand=True)
        head = ttk.Frame(self.main)
        head.pack(fill="x", pady=(0, 6))
        ttk.Label(head, text=APP, style="Title.TLabel").pack(side="left")
        names = list(i18n.LANGUAGES.values())
        self.v_lang = tk.StringVar(value=i18n.LANGUAGES[i18n.get_language()])
        self.cb_lang = ttk.Combobox(head, textvariable=self.v_lang, values=names, state="readonly",
                                    width=18)
        self.cb_lang.pack(side="right")
        self.cb_lang.bind("<<ComboboxSelected>>", lambda e: self._change_language())
        ttk.Label(head, text=t("app_language") + ":", style="Sub.TLabel").pack(side="right", padx=(0, 6))
        self.nb = ttk.Notebook(self.main)
        self.nb.pack(fill="both", expand=True)
        self._build_board_tab()
        self._build_backups_tab()
        self._build_history_tab()
        self._build_log_tab()

    def _fit_height(self) -> None:
        """Window height = what the content needs (taller only while the reset banner shows)."""
        self.root.update_idletasks()
        self.root.geometry(f"{WIDTH}x{self.main.winfo_reqheight()}")

    def _change_language(self) -> None:
        code = next(k for k, v in i18n.LANGUAGES.items() if v == self.v_lang.get())
        if code == i18n.get_language():
            return
        if self.busy:
            self.v_lang.set(i18n.LANGUAGES[i18n.get_language()])
            messagebox.showinfo(APP, t("busy_language"), parent=self.root)
            return
        i18n.set_language(code, save=True)
        log_text = self.log.get("1.0", "end-1c")
        tab = self.nb.index(self.nb.select())
        self.main.destroy()
        self._build_ui()
        self._fit_height()
        self.nb.select(tab)
        self.log.configure(state="normal")
        self.log.insert("1.0", log_text)
        self.log.configure(state="disabled")
        self._detect(query=False)          # labels from detection come in the new language
        self.reload_backups()
        self.reload_history()

    # ------------------------------------------------------------ tabs
    def _build_board_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=10)
        self.nb.add(tab, text=t("tab_board"))
        box = ttk.LabelFrame(tab, text=t("board_now"), padding=10, style="Card.TLabelframe")
        box.pack(fill="x")
        top = ttk.Frame(box)
        top.pack(fill="x")
        self.badge = tk.Canvas(top, width=18, height=18, highlightthickness=0)
        self.badge.pack(side="left", padx=(0, 8))
        self.dot = self.badge.create_oval(2, 2, 16, 16, fill="#757575", outline="")
        self.l_mode = ttk.Label(top, text=t("checking"), font=("Segoe UI", 11, "bold"))
        self.l_mode.pack(side="left")
        self.b_refresh = ttk.Button(top, text=t("query_board"), command=self.full_refresh)
        self.b_refresh.pack(side="right")
        grid = ttk.Frame(box)
        grid.pack(fill="x", pady=(8, 0))
        grid.columnconfigure(1, weight=1)       # free space goes here: 2nd column sits on the right
        self.info = {}
        fields = ["firmware", "usb", "manufacturer", "product", "serial", "mhz", "interfaces",
                  "connection"]
        for i, key in enumerate(fields):
            r, c = divmod(i, 2)
            ttk.Label(grid, text=t("f_" + key) + ":", style="Sub.TLabel").grid(
                row=r, column=c * 2, sticky="w", padx=(0, 6))
            lbl = ttk.Label(grid, text="—")    # one line per value
            lbl.grid(row=r, column=c * 2 + 1, sticky="w", padx=(0, 12))
            self.info[key] = lbl

        acts = ttk.Frame(tab)
        acts.pack(fill="x", pady=8)
        self.b_hid = ttk.Button(acts, text=t("btn_hid"), style="Big.TButton", command=self.do_hid)
        self.b_hid.pack(side="left")
        self.b_restore = ttk.Button(acts, text=t("btn_serial"), style="Big.TButton",
                                    command=self.do_restore)
        self.b_restore.pack(side="left", padx=8)
        self.b_cancel = ttk.Button(acts, text=t("btn_cancel"), command=self.do_cancel, state="disabled")
        self.b_cancel.pack(side="right")
        opt = ttk.Frame(tab)
        opt.pack(fill="x")
        ttk.Checkbutton(opt, text=t("opt_manual"), variable=self.v_manual).pack(side="left")
        ttk.Checkbutton(opt, text=t("opt_simulate"), variable=self.v_sim).pack(side="left", padx=12)
        ttk.Label(opt, text=t("always_backup"), style="Sub.TLabel").pack(side="right")

        self.banner = tk.Label(tab, text=t("banner_tap_rst"), bg="#fff3cd", fg="#7a4f01",
                               font=("Segoe UI", 11, "bold"), pady=6)
        self.stages_box = ttk.LabelFrame(tab, text=t("stages"), padding=(10, 6), style="Card.TLabelframe")
        self.stages_box.pack(fill="x", pady=(8, 0))
        self.stage_lbl = {}
        for i, (key, title) in enumerate(oplog.stages()):
            r, c = divmod(i, 3)
            lbl = tk.Label(self.stages_box, text=f"{ICON['wait']}  {title}", anchor="w",
                           fg=ICON_COLOR["wait"], font=("Segoe UI", 9))
            lbl.grid(row=r, column=c, sticky="w", padx=(0, 12))
            self.stage_lbl[key] = (lbl, title)
        # last step message: always visible inside the Stages box, on one line (longer
        # messages end in "…"; the full text is in the Log tab)
        self.l_last = tk.Label(self.stages_box, text="", fg="#555", anchor="w", font=("Segoe UI", 9))
        self.l_last.grid(row=3, column=0, columnspan=3, sticky="we", pady=(2, 0))
        self._status_is_hint = True
        self._show_hint()
        self.bar = ttk.Progressbar(tab, mode="determinate", maximum=len(oplog.STAGE_KEYS), value=0)
        self.bar.pack(fill="x", pady=(8, 0))
        if self.state.get("label"):
            self._show_state(self.state)

    def _build_backups_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=10)
        self.nb.add(tab, text=t("tab_backups"))
        ttk.Label(tab, text=t("backups_info"), style="Sub.TLabel", wraplength=720).pack(anchor="w")
        cols = ("data", "firmware", "mhz", "tamanho", "situacao")
        self.tv_bk = ttk.Treeview(tab, columns=cols, show="headings", height=8, selectmode="browse")
        for c, key, w in zip(cols, ("col_date", "col_saved_program", "col_mhz", "col_program", "col_status"),
                             (130, 260, 50, 80, 180)):
            self.tv_bk.heading(c, text=t(key))
            self.tv_bk.column(c, width=w, anchor="w")
        self.tv_bk.pack(fill="both", expand=True, pady=6)
        self.tv_bk.bind("<<TreeviewSelect>>", lambda e: self._show_backup_details())
        self.l_bk = ttk.Label(tab, text="", style="Sub.TLabel", wraplength=720)
        self.l_bk.pack(anchor="w")
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(6, 0))
        self.b_bk_restore = ttk.Button(row, text=t("btn_restore_selected"), command=self.do_restore_backup)
        self.b_bk_restore.pack(side="left")
        ttk.Button(row, text=t("btn_refresh"), command=self.reload_backups).pack(side="left", padx=6)
        ttk.Button(row, text=t("btn_open_folder"),
                   command=lambda: os.startfile(backup.backups_dir())).pack(side="right")

    def _build_history_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=10)
        self.nb.add(tab, text=t("tab_history"))
        cols = ("inicio", "operacao", "resultado", "duracao")
        self.tv_hist = ttk.Treeview(tab, columns=cols, show="headings", height=10, selectmode="browse")
        for c, key, w in zip(cols, ("col_start", "col_operation", "col_result", "col_duration"),
                             (140, 170, 330, 70)):
            self.tv_hist.heading(c, text=t(key))
            self.tv_hist.column(c, width=w, anchor="w")
        self.tv_hist.pack(fill="both", expand=True, pady=(0, 6))
        self.tv_hist.bind("<Double-1>", lambda e: self.view_log())
        row = ttk.Frame(tab)
        row.pack(fill="x")
        ttk.Button(row, text=t("btn_view_log"), command=self.view_log).pack(side="left")
        ttk.Button(row, text=t("btn_refresh"), command=self.reload_history).pack(side="left", padx=6)
        ttk.Button(row, text=t("btn_open_logs"),
                   command=lambda: os.startfile(oplog.logs_dir())).pack(side="right")

    def _build_log_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=10)
        self.nb.add(tab, text=t("tab_log"))
        self.log = ScrolledText(tab, font=("Consolas", 9), state="disabled", background="#fbfbfb")
        self.log.pack(fill="both", expand=True)
        ttk.Button(tab, text=t("btn_clear_log"), command=self.clear_log).pack(anchor="e", pady=(6, 0))

    # ------------------------------------------------------------ session log
    def _say(self, msg: str = "") -> None:      # called from any thread
        self.q.put(("log", str(msg)))

    def _append(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")
        line = text.strip()
        if line and not line.startswith("—"):
            self._status_is_hint = False
            self._set_status(line)
        if line == t("tap_rst_now"):
            self.banner.pack(fill="x", pady=(8, 0), before=self.stages_box)
            self._fit_height()

    def _set_status(self, text: str, width: int = 690) -> None:
        """Shows ``text`` on the one-line status, cut with "…" if it does not fit."""
        f = tkfont.Font(font=self.l_last.cget("font"))
        text = " ".join(text.split())
        if f.measure(text) > width:
            while text and f.measure(text + "…") > width:
                text = text[:-1]
            text = text.rstrip() + "…"
        self.l_last.configure(text=text)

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
        if key in ("boot1", "boot2") and status in ("ok", "fail"):
            self.banner.pack_forget()                       # the bootloader showed up (or not)
            self._fit_height()
        if key == "write" and status == "run":
            self.b_cancel.configure(state="disabled")      # the write is never interrupted
        done = sum(1 for k, (l, _) in self.stage_lbl.items()
                   if l.cget("text")[0] in (ICON["ok"], ICON["skip"]))
        self.bar.configure(value=done)

    # ------------------------------------------------------------ board state
    def _show_hint(self) -> None:
        """Guidance on the status line while no operation has run (depends on the board)."""
        if not self._status_is_hint or self.busy:
            return
        kind = self.state.get("kind")
        if not self.state.get("label"):
            self._set_status(t("searching"))
        elif kind in ("hid", "cdc"):
            self._set_status(t("idle_ready"))
        elif kind == "bootloader":
            self._set_status(t("idle_bootloader"))
        else:
            self._set_status(t("idle_connect"))

    def _show_state(self, st: dict) -> None:
        self.state = st
        self._refreshing = False
        self._show_hint()
        kind = st.get("kind")
        mode_key, color = KIND_STYLE.get(kind, KIND_STYLE[None])
        mode = t(mode_key)
        if st.get("count", 0) > 1:
            mode += "  ·  ⚠ " + t("boards_connected", count=st["count"])
        self.badge.itemconfigure(self.dot, fill=color)
        self.l_mode.configure(text=mode, foreground=color)
        vp = st.get("vidpid")
        vendor = VENDOR_NAMES.get(vp[0], "") if vp else ""
        if vp and vp[0] == FIRMWARE_VID:
            vendor += f" ({t('this_project')})"
        values = {
            "firmware": st.get("version") or ("—" if not kind else st.get("label", "—")),
            "usb": f"{vp[0]:04X}:{vp[1]:04X}" + (f" ({vendor})" if vendor else "") if vp else "—",
            "manufacturer": st.get("manufacturer") or (t("not_reported") if kind == "cdc" else "—"),
            "product": st.get("product") or "—",
            "serial": st.get("serial") or "—",
            "mhz": mhz_text(st.get("mhz")) or (t("not_identified") if kind else "—"),
            "interfaces": (("HID: " if kind == "hid" else "") + ", ".join(st.get("interfaces") or []))
                          if st.get("interfaces") else "—",
            "connection": (t("connected_port", port=st["port"]) if st.get("port") else t("connected"))
                          if kind else t("no_compatible_board"),
        }
        for k, v in values.items():
            self.info[k].configure(text=v)

    def _detect(self, query: bool) -> None:
        def job():
            try:
                st = fwflash.detect_board(query=query)
            except Exception as exc:  # noqa: BLE001
                st = {"kind": None, "label": t("detect_error", err=exc)}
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
        self.l_mode.configure(text=t("querying"))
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
            sit = t("bk_ok") if c.restorable else (t("bk_ok_empty") if c.ok else t("bk_problem"))
            self.tv_bk.insert("", "end", iid=str(i), values=(when, prog, m.get("mhz", "?"), size, sit))
        self.l_bk.configure(text=t("bk_count", count=len(items), folder=backup.backups_dir()))

    def _selected_backup(self):
        sel = self.tv_bk.selection()
        return self.backups[int(sel[0])] if sel else None

    def _show_backup_details(self) -> None:
        c = self._selected_backup()
        if not c:
            return
        b = c.meta.get("board", {})
        txt = t("bk_details", file=c.path.name, board=b.get("label", "?"), usb=b.get("vidpid", "?"),
                serial=b.get("serial") or "?", sha=c.meta.get("sha256", "?")[:12])
        if c.problems:
            txt += " · " + "; ".join(c.problems)
        self.l_bk.configure(text=txt)

    def reload_history(self) -> None:
        self.history = oplog.read_history(with_log_only=True)   # deleted logs disappear
        self.tv_hist.delete(*self.tv_hist.get_children())
        for i, h in enumerate(self.history):
            self.tv_hist.insert("", "end", iid=str(i), values=(
                h.get("start", "").replace("T", " "), h.get("operation", ""),
                ("✓ " if h.get("code") == 0 else "✗ ") + result_text(h.get("code")),
                f"{h.get('seconds', 0)} s"))

    def view_log(self) -> None:
        sel = self.tv_hist.selection()
        if not sel:
            messagebox.showinfo(APP, t("choose_operation"), parent=self.root)
            return
        path = Path(self.history[int(sel[0])].get("log", ""))
        win = tk.Toplevel(self.root)
        win.title(f"Log - {path.name}")
        win.geometry("820x480")
        text = ScrolledText(win, font=("Consolas", 9))
        text.pack(fill="both", expand=True)
        try:
            text.insert("1.0", path.read_text(encoding="utf-8"))
        except OSError as exc:
            text.insert("1.0", t("log_open_failed", err=exc))
        text.configure(state="disabled")

    # ------------------------------------------------------------ operations
    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        for b in (self.b_hid, self.b_restore, self.b_refresh, self.b_bk_restore):
            b.configure(state="disabled" if busy else "normal")
        self.b_cancel.configure(state="normal" if busy else "disabled")
        self.cb_lang.configure(state="disabled" if busy else "readonly")
        if busy:
            self._status_is_hint = False
            self.l_last.configure(text="")
        else:
            self.banner.pack_forget()
        self._fit_height()

    def _start(self, title: str, work, confirm_text: str) -> None:
        # a board query still in progress must not run at the same time as the write
        if self._refreshing:
            self.root.after(150, lambda: self._start(title, work, confirm_text))
            return
        sim = self.v_sim.get()
        if not sim:
            ok = messagebox.askyesno(APP, t("confirm_write", title=title, details=confirm_text),
                                     icon="warning", parent=self.root)
            if not ok:
                return
        self._set_busy(True)
        self._reset_stages()
        self.nb.select(0)
        suffix = t("simulation_suffix") if sim else ""
        self._append(f"\n— {title}{suffix} —")
        method = "manual" if self.v_manual.get() else "auto"
        self.cancel_token = fwflash.CancelToken()
        token = self.cancel_token

        def job():
            oplog.begin(title + suffix)
            try:
                rc = work(method=method, dry_run=sim, cancel=token)
            except Exception:  # noqa: BLE001
                oplog.detail(traceback.format_exc())
                oplog.step(t("unexpected_error"))
                rc = 5
            oplog.end(rc, result_text(rc))
            self.q.put(("done", rc, sim, title))
        threading.Thread(target=job, daemon=True).start()

    def _freq_text(self) -> str:
        mhz = self.state.get("mhz")
        if mhz == 8:
            return t("freq_8")
        if mhz == 16:
            return t("freq_16")
        return t("freq_unknown")

    def _finished(self, rc: int, sim: bool, title: str) -> None:
        self._set_busy(False)
        self.cancel_token = None
        self.full_refresh()
        self.reload_backups()
        self.reload_history()
        msg = result_text(rc)
        if not sim:
            (messagebox.showinfo if rc == 0 else messagebox.showerror)(APP, f"{title}\n\n{msg}", parent=self.root)

    def do_hid(self) -> None:
        self._start(t("btn_hid"), lambda **kw: fwflash.flash(HID_HEX, expect="hid", **kw),
                    self._freq_text())

    def do_restore(self) -> None:
        self._start(t("btn_serial"), lambda **kw: fwflash.flash(CDC_HEX, expect="cdc", **kw),
                    self._freq_text())

    def do_restore_backup(self) -> None:
        c = self._selected_backup()
        if not c:
            messagebox.showinfo(APP, t("choose_backup"), parent=self.root)
            return
        errors, warnings = backup.check_restore(c, self.state)
        if errors:
            messagebox.showerror(APP, t("restore_blocked", errors="\n- ".join(errors)), parent=self.root)
            return
        b = c.meta.get("board", {})
        text = t("restore_details", what=b.get("label") or c.path.name,
                 when=c.meta.get("created", "?"), mhz=c.meta.get("mhz"))
        if warnings:
            text += t("restore_warnings", warnings="\n- ".join(warnings))
        self._start(t("op_restore_backup"), lambda **kw: fwflash.restore(c.path, **kw), text)

    def do_cancel(self) -> None:
        if self.cancel_token is not None:
            self.cancel_token.cancel()
            self._append(t("cancelling"))
            self.b_cancel.configure(state="disabled")

    def on_close(self) -> None:
        if self.busy:
            messagebox.showwarning(APP, t("busy_close"), parent=self.root)
            return
        self._closing = True
        self.root.destroy()


def autotest() -> int:
    """Opens the window, queries the board and simulates both actions (nothing is written).

    Also switches the language once, to check that the window can be rebuilt.
    """
    import tempfile
    if "PROMICRO_DATA_DIR" not in os.environ:        # temporary folder, removed at the end
        import atexit
        import shutil
        tmp = tempfile.mkdtemp(prefix="promicro_autoteste_")
        os.environ["PROMICRO_DATA_DIR"] = tmp
        atexit.register(shutil.rmtree, tmp, ignore_errors=True)
    root = tk.Tk()
    app = ProMicroApp(root)
    out = []
    first_lang = i18n.get_language()
    other = "en" if first_lang == "pt" else "pt"

    def capture(text):
        out.append(text)
        ProMicroApp._append(app, text)
    app._append = capture

    def switch(lang):
        app.v_lang.set(i18n.LANGUAGES[lang])
        app._change_language()

    steps = [lambda: app.full_refresh(),
             lambda: (app.v_sim.set(True), app.do_hid()),
             lambda: switch(other),
             lambda: app.do_restore(),
             lambda: switch(first_lang),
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
    print("state:", app.state.get("label"))
    print("\n".join(out))
    done = [i18n.MESSAGES["sim_done"][lang] for lang in i18n.LANGUAGES]
    return 0 if sum(any(d in x for d in done) for x in out) == 2 else 1


if __name__ == "__main__":
    if "--autoteste" in sys.argv:
        sys.exit(autotest())
    root = tk.Tk()
    ProMicroApp(root)
    root.mainloop()
