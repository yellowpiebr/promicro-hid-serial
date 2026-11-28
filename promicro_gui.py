"""Pro Micro HID Serial - interface gráfica (tkinter, sem dependências).

Mostra o que o Pro Micro roda agora e troca o firmware:
  Ativar modo HID    -> firmware USB HID (sem CDC / sem porta COM)
  Ativar modo Serial -> firmware com CDC (porta COM)
Os dois firmwares vão embutidos no programa; não é feito backup.

    pyw promicro_gui.py            (ou "Pro Micro HID Serial.exe")
    py  promicro_gui.py --autoteste
"""
from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import fwflash

# versão por frequência da placa: 16 MHz (Pro Micro 5 V) / 8 MHz (Pro Micro 3,3 V)
HID_HEX = {16: fwflash.FIRMWARE_DIR / "HIDBridge-2.0.0-hid-16MHz.hex",
           8: fwflash.FIRMWARE_DIR / "HIDBridge-2.0.0-hid-8MHz.hex"}
CDC_HEX = {16: fwflash.FIRMWARE_DIR / "HIDBridge-1.1.0-cdc-16MHz.hex",
           8: fwflash.FIRMWARE_DIR / "HIDBridge-1.0.1-cdc-8MHz.hex"}
MHZ_TEXT = {16: "16 MHz (5 V)", 8: "8 MHz (3,3 V)"}
REFRESH_MS = 3000

KIND_STYLE = {   # tipo -> (texto do modo, cor)
    "hid": ("USB HID - sem porta COM", "#2e7d32"),
    "cdc": ("Com CDC - porta serial", "#1565c0"),
    "bootloader": ("Bootloader (modo gravação)", "#ef6c00"),
    None: ("Nenhuma placa reconhecida", "#757575"),
}

RESULT_TEXT = {
    0: "Concluído com sucesso.",
    1: "Cancelado.",
    2: "O arquivo do programa não foi encontrado.",
    3: "O Arduino não respondeu. Tente de novo marcando 'Reset manual' e encoste o "
       "RST no GND duas vezes quando for pedido.",
    4: "Gravação proibida: não foi possível confirmar uma versão compatível com a "
       "frequência desta placa. Nada foi alterado.",
    5: "Não foi possível gravar. Tente de novo; se o Arduino não responder, marque "
       "'Reset manual'.",
    6: "O Arduino voltou de um jeito diferente do esperado.",
    7: "Há mais de um Arduino conectado. Deixe conectado só o que vai ser gravado "
       "e tente de novo.",
}


class ProMicroApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.q: "queue.Queue[tuple]" = queue.Queue()
        self.busy = False
        self.state: dict = {"kind": None, "label": "verificando..."}
        self._refreshing = False
        self._closing = False
        # o registro mostra só os passos simples; mensagens técnicas são descartadas
        fwflash.say = lambda msg="": None
        fwflash.step = self._say

        root.title("Pro Micro HID Serial")
        root.geometry("640x500")
        root.resizable(False, False)       # tamanho fixo
        style = ttk.Style(root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Title.TLabel", font=("Segoe UI", 16, "bold"))
        style.configure("Sub.TLabel", foreground="#555")
        style.configure("Big.TButton", font=("Segoe UI", 10, "bold"), padding=(10, 6))
        style.configure("Card.TLabelframe.Label", font=("Segoe UI", 10, "bold"))

        main = ttk.Frame(root, padding=12)
        main.pack(fill="both", expand=True)

        # ---- cabeçalho
        ttk.Label(main, text="Pro Micro HID Serial", style="Title.TLabel").pack(anchor="w",
                                                                             pady=(0, 8))

        # ---- placa agora
        box = ttk.LabelFrame(main, text="Placa agora", padding=10, style="Card.TLabelframe")
        box.pack(fill="x")
        self.badge = tk.Canvas(box, width=18, height=18, highlightthickness=0)
        self.badge.grid(row=0, column=0, rowspan=2, padx=(0, 10))
        self.dot = self.badge.create_oval(2, 2, 16, 16, fill="#757575", outline="")
        self.l_mode = ttk.Label(box, text="verificando...", font=("Segoe UI", 11, "bold"))
        self.l_mode.grid(row=0, column=1, sticky="w")
        self.l_detail = ttk.Label(box, text="", style="Sub.TLabel")
        self.l_detail.grid(row=1, column=1, sticky="w")
        self.b_refresh = ttk.Button(box, text="Consultar placa", command=self.full_refresh)
        self.b_refresh.grid(row=0, column=2, rowspan=2, sticky="e")
        box.columnconfigure(1, weight=1)

        # ---- ações
        acts = ttk.Frame(main)
        acts.pack(fill="x", pady=10)
        acts.columnconfigure((0, 1), weight=1, uniform="a")

        c1 = ttk.LabelFrame(acts, text="Modo HID", padding=10,
                            style="Card.TLabelframe")
        c1.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.b_hid = ttk.Button(c1, text="Ativar modo HID", style="Big.TButton",
                                command=self.do_hid)
        self.b_hid.pack(anchor="w")

        c2 = ttk.LabelFrame(acts, text="Modo Serial", padding=10,
                            style="Card.TLabelframe")
        c2.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        self.b_restore = ttk.Button(c2, text="Ativar modo Serial", style="Big.TButton",
                                    command=self.do_restore)
        self.b_restore.pack(anchor="w")

        # ---- opções
        opt = ttk.Frame(main)
        opt.pack(fill="x")
        self.v_manual = tk.BooleanVar(value=False)
        self.v_sim = tk.BooleanVar(value=False)
        ttk.Checkbutton(opt, text="Reset manual (RST no GND)", variable=self.v_manual).pack(side="left")
        ttk.Checkbutton(opt, text="Só simular (não grava)", variable=self.v_sim).pack(side="left", padx=12)

        # ---- aviso de reset manual
        self.banner = tk.Label(main, text="⚠  Dê DOIS toques rápidos de RST no GND do Pro Micro AGORA",
                               bg="#fff3cd", fg="#7a4f01", font=("Segoe UI", 11, "bold"), pady=6)

        # ---- progresso
        pr = ttk.Frame(main)
        pr.pack(fill="x", pady=(10, 4))
        # parada = modo determinado em 0 (vazia); o modo "indeterminate" parado
        # mostra um pedaço preenchido
        self.bar = ttk.Progressbar(pr, mode="determinate", length=200, maximum=100, value=0)
        self.bar.pack(side="left", fill="x", expand=True)

        # ---- registro
        self.log = ScrolledText(main, height=6, font=("Consolas", 9), state="disabled",
                                background="#fbfbfb")
        self.log.pack(fill="both", expand=True)

        bot = ttk.Frame(main)
        bot.pack(fill="x", pady=(8, 0))
        ttk.Button(bot, text="Limpar registro", command=self.clear_log).pack(side="right")

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(100, self._pump)
        self.root.after(200, self.light_refresh)

    # ------------------------------------------------------------ registro
    def _say(self, msg: str = "") -> None:      # chamado em qualquer thread
        self.q.put(("log", str(msg)))

    def _append(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")
        t = text.strip()
        if "RST no GND" in t:
            self.banner.pack(fill="x", pady=(8, 0), before=self.bar.master)
        elif t.startswith(("Arduino pronto", "Salvando")):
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
                elif kind == "done":
                    self._finished(*rest)
        except queue.Empty:
            pass
        if not self._closing:
            self.root.after(80, self._pump)

    # ------------------------------------------------------------ estado da placa
    def _show_state(self, st: dict) -> None:
        self.state = st
        self._refreshing = False
        mode, color = KIND_STYLE.get(st.get("kind"), KIND_STYLE[None])
        if st.get("kind") == "cdc":
            mode = f"Com CDC - porta serial {st.get('port')}"
        self.badge.itemconfigure(self.dot, fill=color)
        self.l_mode.configure(text=mode, foreground=color)
        detail = st.get("label", "")
        vp = st.get("vidpid")
        if vp and f"{vp[0]:04X}" not in detail:
            detail += f"  ·  USB {vp[0]:04X}:{vp[1]:04X}"
        if st.get("kind"):
            detail += f"  ·  placa de {MHZ_TEXT.get(st.get('mhz'), 'frequência ainda não identificada')}"
        if st.get("count", 0) > 1:
            detail += f"  ·  ⚠ {st['count']} placas conectadas"
        self.l_detail.configure(text=detail)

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
        """Consulta periódica leve: não abre a porta COM nem envia comandos."""
        if not self.busy and not self._refreshing and not self._closing:
            self._detect(query=False)
        if not self._closing:
            self.root.after(REFRESH_MS, self.light_refresh)

    def full_refresh(self) -> None:
        if self.busy:
            return
        self.l_mode.configure(text="consultando...")
        self._detect(query=True)

    # ------------------------------------------------------------ gravação
    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        for b in (self.b_hid, self.b_restore, self.b_refresh):
            b.configure(state="disabled" if busy else "normal")
        if busy:
            self.bar.configure(mode="indeterminate")
            self.bar.start(12)
        else:
            self.bar.stop()
            self.bar.configure(mode="determinate", value=0)
            self.banner.pack_forget()

    def _run(self, hexfiles: dict, expect, title: str) -> None:
        # uma consulta à placa ainda em andamento não pode correr junto com a gravação
        if self._refreshing:
            self.root.after(150, lambda: self._run(hexfiles, expect, title))
            return
        sim = self.v_sim.get()
        if not sim:
            mhz = self.state.get("mhz")
            if mhz == 8:
                freq = ("⚠ Placa de 3,3 V (8 MHz) identificada.\n"
                        "Será gravada a versão de 8 MHz, própria para esta placa.")
            elif mhz == 16:
                freq = "Placa de 5 V (16 MHz) identificada."
            else:
                freq = ("A frequência da placa (16 ou 8 MHz) ainda não foi identificada: ela "
                        "será confirmada antes de gravar, e a versão certa será escolhida. "
                        "Se não for possível confirmar, a gravação será cancelada.")
            ok = messagebox.askyesno(
                "Pro Micro HID Serial",
                f"{title}\n\n{freq}\n\n"
                "Não desconecte a placa durante o processo.\n\nContinuar?",
                icon="warning", parent=self.root)
            if not ok:
                return
        self._set_busy(True)
        self._append(f"\n— {title}{' (simulação)' if sim else ''} —")
        method = "manual" if self.v_manual.get() else "auto"

        def job():
            try:
                rc = fwflash.flash(hexfiles, dry_run=sim, expect=expect, method=method)
            except SystemExit:           # avrdude não encontrado
                fwflash.step("A ferramenta de gravação não foi encontrada. Instale o "
                             "Arduino IDE com 'Arduino AVR Boards'.")
                rc = 5
            except Exception:  # noqa: BLE001
                fwflash.step("Ocorreu um erro inesperado. Tente de novo.")
                rc = 5
            self.q.put(("done", rc, sim, title))
        threading.Thread(target=job, daemon=True).start()

    def _finished(self, rc: int, sim: bool, title: str) -> None:
        self._set_busy(False)
        self.full_refresh()
        msg = RESULT_TEXT.get(rc, "Não foi possível concluir.")
        if not sim:
            (messagebox.showinfo if rc == 0 else messagebox.showerror)(
                "Pro Micro HID Serial", f"{title}\n\n{msg}", parent=self.root)

    def do_hid(self) -> None:
        self._run(HID_HEX, "hid", "Ativar modo HID")

    def do_restore(self) -> None:
        self._run(CDC_HEX, "cdc", "Ativar modo Serial")

    def on_close(self) -> None:
        if self.busy:
            messagebox.showwarning("Pro Micro HID Serial",
                                   "Há uma gravação em andamento. Aguarde terminar para não "
                                   "deixar a placa no meio da gravação.", parent=self.root)
            return
        self._closing = True
        self.root.destroy()


def autotest() -> int:
    """Abre a janela, consulta a placa e simula as duas ações (nada é gravado)."""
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
    return 0 if any("Simulação" in x for x in out) else 1


if __name__ == "__main__":
    if "--autoteste" in sys.argv:
        sys.exit(autotest())
    root = tk.Tk()
    ProMicroApp(root)
    root.mainloop()
