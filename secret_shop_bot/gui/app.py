"""The window: 1 · verify the system, 2 · test without spending (dry-run), 3 · run for real.

Every action first runs the preflight (never clicks) on the exact config the run will use. The real run is
never blocked by a missing dry-run, only warned about.
"""
from __future__ import annotations

import argparse
import logging
import os
import queue
import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from secret_shop_bot.gui import model
from secret_shop_bot.gui.log_view import LogView
from secret_shop_bot.gui.worker import Verified, Worker, attach_log, run, verify
from secret_shop_bot.session import FAIL, OK, WARN, last_dry_run

log = logging.getLogger("secret_shop_bot")

BACKENDS = {"postmessage": "Direto na janela (padrão)", "mouse_borrow": "Usando o mouse por um instante"}
ICONS = {OK: "✔", WARN: "⚠", FAIL: "✖"}
DRY_RUN_WARNING = ("⚠  Você ainda não rodou o teste sem gastar com esta configuração. "
                   "Recomendado antes do modo real.")


class App:
    def __init__(self, root: tk.Tk, base_cfg, dark: bool, config_path: str | Path = "config.yaml"):
        self.root, self.base, self.dark = root, base_cfg, dark
        self.config_path = Path(config_path)
        self.prefs = model.load_prefs(model.prefs_path(self.config_path))
        self.events: queue.Queue = queue.Queue()
        self._log_handler = attach_log(self.events)
        self.worker = Worker(self.events)
        self.control = None
        self.pending: str | None = None      # what to do after the verification: None | "test" | "real"
        self.run_cfg = None
        self.verified: Verified | None = None
        self.run_started: float | None = None
        self.session_dir: str | None = None
        self.report_dir: str | None = None
        self.image_path: Path | None = None
        self.sticky: tuple[str, str] | None = None   # (kind, text) shown in the banner until the next action
        self.closing = False
        self._photo = None
        self._hints = {}

        root.title("Secret Shop Bot")
        root.geometry("1220x840")
        root.minsize(940, 680)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.report_callback_exception = self._callback_error
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=0)  # settings/tabs always get the height they need
        root.rowconfigure(3, weight=1)  # the log takes what is left

        self._build_steps()
        self._build_banner()
        body = ttk.Frame(root, padding=(14, 6, 14, 0))
        body.grid(row=2, column=0, sticky="nsew")
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)
        self._build_settings(body)
        self._build_tabs(body)
        self.logview = LogView(root, dark, open_runs=lambda: self.open_path(self.base.audit.runs_dir))
        self.logview.grid(row=3, column=0, sticky="nsew", padx=14, pady=(10, 14))

        self.set_idle()
        log.info("pronto. Abra o jogo na tela do Secret Shop e clique em 1 · Verificar sistema")
        root.after(100, self.pump)
        root.after(500, self.tick)

    # --- layout ---------------------------------------------------------------------------
    def _build_steps(self) -> None:
        bar = ttk.Frame(self.root, padding=(14, 12, 14, 4))
        bar.grid(row=0, column=0, sticky="ew")
        self.step_btn = {}
        steps = [("verify", "1 · Verificar sistema", self.on_verify),
                 ("test", "2 · Teste sem gastar", self.on_test),
                 ("real", "3 · Rodar de verdade", self.on_real)]
        for i, (key, text, cmd) in enumerate(steps):
            b = ttk.Button(bar, text=text, command=cmd, width=24)
            b.pack(side="left")
            b.base_text = text
            self.step_btn[key] = b
            if i < len(steps) - 1:
                ttk.Label(bar, text="→").pack(side="left", padx=8)
        self.busy_label = ttk.Label(bar, text="")
        self.busy_label.pack(side="right")

    def _build_banner(self) -> None:
        self.banner = ttk.Label(self.root, text="", padding=(16, 4))
        self.banner.grid(row=1, column=0, sticky="ew")
        self.banner.bind("<Configure>", lambda e: self.banner.configure(wraplength=max(e.width - 32, 300)))

    def _build_settings(self, parent) -> None:
        box = ttk.LabelFrame(parent, text="Configuração", padding=12)
        box.grid(row=0, column=0, sticky="nsw", padx=(0, 12))
        s = self.base.stop
        self.vars = {
            "test_refreshes": tk.StringVar(value=str(self.prefs.get("test_refreshes", 5))),
            "real_refreshes": tk.StringVar(value="" if s.max_refreshes is None else str(s.max_refreshes)),
            "min_skystones": tk.StringVar(value="" if s.min_skystones is None else str(s.min_skystones)),
            "min_gold": tk.StringVar(value="" if s.min_gold is None else str(s.min_gold)),
            "gold": tk.StringVar(), "skystones": tk.StringVar(),
        }
        rows = [("test_refreshes", "Refreshes no teste"), ("real_refreshes", "Refreshes no modo real"),
                ("min_skystones", "Piso de skystones"), ("min_gold", "Piso de gold")]
        self.form_widgets = []
        for r, (key, label) in enumerate(rows):
            ttk.Label(box, text=label).grid(row=r, column=0, sticky="w", pady=4)
            e = ttk.Entry(box, textvariable=self.vars[key], width=12)
            e.grid(row=r, column=1, sticky="e", padx=(10, 0), pady=4)
            self.form_widgets.append(e)
        ttk.Label(box, text="Piso vazio = sem piso (pode gastar até acabar)", foreground="#8a8a8a",
                  font=("Segoe UI", 8)).grid(row=4, column=0, columnspan=2, sticky="w")

        ttk.Label(box, text="Comprar").grid(row=5, column=0, sticky="w", pady=(12, 2))
        self.target_vars = {}
        chosen = self.prefs.get("targets")
        if chosen is not None and not set(chosen) & {t.name for t in self.base.targets}:
            chosen = None  # saved names no longer in config.yaml: start with everything checked
        for i, t in enumerate(self.base.targets):
            v = tk.BooleanVar(value=chosen is None or t.name in chosen)
            v.trace_add("write", lambda *_: self.update_steps())
            cb = ttk.Checkbutton(box, text=t.name, variable=v)
            cb.grid(row=6 + i, column=0, columnspan=2, sticky="w")
            self.form_widgets.append(cb)
            self.target_vars[t.name] = v
        r = 6 + len(self.base.targets)

        self.adv_btn = ttk.Button(box, text="▸ Avançado", command=self.toggle_advanced)
        self.adv_btn.grid(row=r, column=0, columnspan=2, sticky="w", pady=(14, 4))
        self.adv = ttk.Frame(box)
        self.adv.grid(row=r + 1, column=0, columnspan=2, sticky="ew")
        self.adv.grid_remove()
        ttk.Label(self.adv, text="Envio de cliques").grid(row=0, column=0, columnspan=2, sticky="w")
        self.backend = ttk.Combobox(self.adv, values=list(BACKENDS.values()), state="readonly", width=30)
        self.backend.set(BACKENDS.get(self.base.input.backend, BACKENDS["postmessage"]))
        self.backend.bind("<<ComboboxSelected>>", lambda e: self.update_steps())
        self.backend.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(2, 8))
        self.form_widgets.append(self.backend)
        for i, (key, label) in enumerate([("gold", "Gold atual"), ("skystones", "Skystones atuais")]):
            ttk.Label(self.adv, text=label).grid(row=2 + i, column=0, sticky="w", pady=3)
            e = ttk.Entry(self.adv, textvariable=self.vars[key], width=12)
            e.grid(row=2 + i, column=1, sticky="e", padx=(10, 0), pady=3)
            self.form_widgets.append(e)
        ttk.Label(self.adv, text="Saldo vazio = ler da tela do jogo (não é salvo)", foreground="#8a8a8a",
                  font=("Segoe UI", 8)).grid(row=4, column=0, columnspan=2, sticky="w")

        box.rowconfigure(r + 2, weight=1)
        self.save_btn = ttk.Button(box, text="Salvar como padrão", command=self.on_save)
        self.save_btn.grid(row=r + 3, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        self.form_widgets.append(self.save_btn)

    def _build_tabs(self, parent) -> None:
        self.tabs = ttk.Notebook(parent)
        self.tabs.grid(row=0, column=1, sticky="nsew")

        # verification
        v = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(v, text="Verificação")
        v.columnconfigure(0, weight=1)
        v.rowconfigure(0, weight=1)
        self.checks = ttk.Treeview(v, columns=("result",), show="tree headings", height=9, selectmode="browse")
        self.checks.heading("#0", text="Verificação", anchor="w")
        self.checks.heading("result", text="Resultado", anchor="w")
        self.checks.column("#0", width=230, minwidth=200, stretch=False)
        self.checks.column("result", width=200, minwidth=120, stretch=True)
        self.checks.tag_configure(FAIL, foreground="#ff7070" if self.dark else "#c42b1c")
        self.checks.tag_configure(WARN, foreground="#e8b931" if self.dark else "#9a6700")
        self.checks.bind("<<TreeviewSelect>>", lambda e: self._show_hint())
        self.checks.grid(row=0, column=0, sticky="nsew")
        self.hint = ttk.Label(v, text="Clique em 1 · Verificar sistema. Nada é clicado no jogo.",
                              wraplength=520, justify="left")
        self.hint.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        self.hint.bind("<Configure>", lambda e: self.hint.configure(wraplength=max(e.width - 4, 200)))
        side = ttk.Frame(v)
        side.grid(row=0, column=1, rowspan=2, sticky="n", padx=(12, 0))
        ttk.Label(side, text="O que o bot enxerga").pack(anchor="w")
        self.image = ttk.Label(side, text="(sem imagem ainda)", anchor="center", width=34)
        self.image.pack(pady=(4, 4))
        ttk.Label(side, text="verde = alvo disponível · cinza = já comprado", foreground="#8a8a8a",
                  font=("Segoe UI", 8)).pack(anchor="w")
        self.open_image_btn = ttk.Button(side, text="Abrir imagem", state="disabled",
                                         command=lambda: self.open_path(self.image_path))
        self.open_image_btn.pack(anchor="w", pady=(6, 0))

        # session
        s = ttk.Frame(self.tabs, padding=14)
        self.tabs.add(s, text="Sessão")
        s.columnconfigure(1, weight=1)
        self.mode_label = ttk.Label(s, text="Nenhuma sessão ainda", font=("Segoe UI Semibold", 14))
        self.mode_label.grid(row=0, column=0, columnspan=2, sticky="w")
        self.state_label = ttk.Label(s, text="")
        self.state_label.grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 10))
        self.progress_label = ttk.Label(s, text="Refresh 0 / 0")
        self.progress_label.grid(row=2, column=0, columnspan=2, sticky="w")
        self.progress = ttk.Progressbar(s, maximum=1, value=0)
        self.progress.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(2, 10))
        self.stat = {}
        for r, (key, label) in enumerate([("balance", "Saldo"), ("spent", "Gasto"), ("bought", "Comprados"),
                                          ("cancelled", "Compras simuladas"), ("elapsed", "Tempo")]):
            ttk.Label(s, text=label, foreground="#8a8a8a").grid(row=4 + r, column=0, sticky="w", padx=(0, 16))
            self.stat[key] = ttk.Label(s, text="–")
            self.stat[key].grid(row=4 + r, column=1, sticky="w")
        btns = ttk.Frame(s)
        btns.grid(row=9, column=0, columnspan=2, sticky="w", pady=(14, 0))
        self.pause_btn = ttk.Button(btns, text="⏸  Pausar", command=self.on_pause, width=12)
        self.pause_btn.pack(side="left", padx=(0, 6))
        self.stop_btn = ttk.Button(btns, text="■  Parar", command=self.on_stop, style="Accent.TButton", width=12)
        self.stop_btn.pack(side="left", padx=(0, 6))
        self.session_btn = ttk.Button(btns, text="Abrir registros da sessão",
                                      command=lambda: self.open_path(self.session_dir))
        self.session_btn.pack(side="left", padx=(0, 6))
        self.report_btn = ttk.Button(btns, text="Abrir relatório de erro",
                                     command=lambda: self.open_path(self.report_dir))
        self.summary = ttk.Label(s, text="", justify="left", wraplength=560)
        self.summary.grid(row=10, column=0, columnspan=2, sticky="w", pady=(12, 0))
        self.session_tab = s

    def toggle_advanced(self) -> None:
        if self.adv.winfo_ismapped():
            self.adv.grid_remove()
            self.adv_btn.configure(text="▸ Avançado")
        else:
            self.adv.grid()
            self.adv_btn.configure(text="▾ Avançado")

    # --- form ---------------------------------------------------------------------------------
    def read_form(self, quiet: bool = False) -> model.FormValues | None:
        try:
            g = self.vars
            backend = next((k for k, v in BACKENDS.items() if v == self.backend.get()), "postmessage")
            return model.FormValues(
                test_refreshes=model.parse_int(g["test_refreshes"].get(), "Refreshes no teste", required=True,
                                               minimum=1),
                real_refreshes=model.parse_int(g["real_refreshes"].get(), "Refreshes no modo real",
                                               required=False, minimum=1),
                min_skystones=model.parse_int(g["min_skystones"].get(), "Piso de skystones", required=False),
                min_gold=model.parse_int(g["min_gold"].get(), "Piso de gold", required=False),
                targets=[n for n, v in self.target_vars.items() if v.get()],
                input_backend=backend,
                gold=model.parse_int(g["gold"].get(), "Gold atual", required=False),
                skystones=model.parse_int(g["skystones"].get(), "Skystones atuais", required=False),
            )
        except model.FormError as e:
            if not quiet:
                messagebox.showwarning("Configuração", str(e), parent=self.root)
            return None

    def dry_run_done(self) -> str | None:
        values = self.read_form(quiet=True)
        if values is None or not values.targets:
            return None
        try:
            return last_dry_run(model.effective_config(self.base, values, dry_run=True))
        except model.FormError:
            return None

    # --- state ----------------------------------------------------------------------------------
    def verify_state(self) -> str | None:
        if self.verified is None:
            return None
        return FAIL if model.run_blockers(self.verified.preflight, real=False) else OK

    def update_steps(self) -> None:
        dry = self.dry_run_done()
        v = self.verify_state()
        marks = {"verify": {OK: "  ✔", FAIL: "  ✖"}.get(v, ""), "test": "  ✔" if dry else "", "real": ""}
        nxt = "verify" if v != OK else ("test" if not dry else "real")
        for key, b in self.step_btn.items():
            b.configure(text=b.base_text + marks[key], style="Accent.TButton" if key == nxt else "TButton")
        if self.sticky:
            kind, text = self.sticky
        elif not dry:
            kind, text = "warn", DRY_RUN_WARNING
        else:
            kind, text = "ok", f"✔  Teste sem gastar feito com esta configuração em {dry}."
        colors = {"warn": ("#e8b931", "#9a6700"), "error": ("#ff7070", "#c42b1c"), "ok": ("#6ccb5f", "#0f7b0f"),
                  "info": ("#e4e4e4", "#1c1c1c")}[kind]
        self.banner.configure(text=text, foreground=colors[0] if self.dark else colors[1])

    def say(self, kind: str | None, text: str = "") -> None:
        self.sticky = (kind, text) if kind else None
        self.update_steps()

    def set_busy(self, text: str) -> None:
        for b in self.step_btn.values():
            b.state(["disabled"])
        for w in self.form_widgets:
            w.state(["disabled"])
        self.busy_label.configure(text=text)

    def set_idle(self) -> None:
        for b in self.step_btn.values():
            b.state(["!disabled"])
        for w in self.form_widgets:
            w.state(["!disabled"] if not isinstance(w, ttk.Combobox) else ["!disabled", "readonly"])
        self.busy_label.configure(text="")
        self.pause_btn.state(["disabled"])
        self.stop_btn.state(["disabled"])
        self.pending = None
        self.update_steps()

    # --- actions ---------------------------------------------------------------------------------
    def on_save(self) -> None:
        """Make the form the default: shared values go to config.yaml (comments kept), the rest to interface.json."""
        from secret_shop_bot.config import ConfigError, load_config
        from secret_shop_bot.config_edit import save_values

        values = self.read_form()
        if values is None:
            return
        if not values.targets:
            messagebox.showwarning("Configuração", "Marque pelo menos um item para comprar", parent=self.root)
            return
        try:
            save_values(self.config_path, model.config_updates(values))
            self.base = load_config(self.config_path)
            self.prefs = model.prefs_from(values)
            model.save_prefs(model.prefs_path(self.config_path), self.prefs)
        except (ConfigError, OSError) as e:
            log.error("não consegui salvar a configuração: %s", e)
            messagebox.showerror("Salvar como padrão", f"Não consegui salvar:\n\n{e}", parent=self.root)
            return
        log.info("configuração salva como padrão em %s", self.config_path)
        self.say("ok", f"✔  Salvo como padrão em {self.config_path.name}. "
                       "Os arquivos .bat também passam a usar os refreshes, os pisos e o envio de cliques salvos.")

    # --- actions ---------------------------------------------------------------------------------
    def on_verify(self) -> None:
        self.start_flow(None)

    def on_test(self) -> None:
        self.start_flow("test")

    def on_real(self) -> None:
        self.start_flow("real")

    def start_flow(self, purpose: str | None) -> None:
        if self.worker.busy:
            return
        values = self.read_form()
        if values is None:
            return
        if purpose == "real" and values.real_refreshes is None:
            messagebox.showwarning("Configuração", "Preencha quantos refreshes fazer no modo real.",
                                   parent=self.root)
            return
        try:
            cfg = model.effective_config(self.base, values, dry_run=purpose != "real")
        except model.FormError as e:
            messagebox.showwarning("Configuração", str(e), parent=self.root)
            return
        self.say(None)
        self.pending, self.run_cfg = purpose, cfg
        self.tabs.select(0)
        self.set_busy("Verificando o sistema…")
        self.worker.start("verify", verify, cfg, values.gold, values.skystones)

    def after_verify(self, v: Verified) -> None:
        self.show_verification(v)
        purpose = self.pending
        if purpose is None:
            blockers = model.run_blockers(v.preflight, real=False)
            if blockers:
                self.say("error", f"✖  {blockers[0].label}: {blockers[0].message}. {blockers[0].hint}")
            else:
                nxt = "" if self.dry_run_done() else " Próximo passo: 2 · Teste sem gastar."
                self.say("ok", "✔  Sistema pronto." + nxt)
            self.set_idle()
            return
        real = purpose == "real"
        blockers = model.run_blockers(v.preflight, real=real)
        if blockers:
            b = blockers[0]
            self.say("error", f"✖  Não dá para começar. {b.label}: {b.message}. {b.hint}".rstrip(". ") + ".")
            self.set_idle()
            return
        if real:
            choice = ask_real(self.root, model.confirm_lines(self.run_cfg, v.preflight.balance_sources),
                              dry_done=bool(last_dry_run(self.run_cfg)), dark=self.dark)
            if choice == "test":
                self.set_idle()
                self.start_flow("test")
                return
            if choice != "run":
                log.info("modo real cancelado pelo usuário")
                self.set_idle()
                return
        self.start_session(v)

    def start_session(self, v: Verified) -> None:
        from secret_shop_bot.core.control import Control

        cfg = self.run_cfg
        self.control = Control()
        self.session_dir = self.report_dir = None
        self.report_btn.pack_forget()
        self.summary.configure(text="")
        dry = cfg.dry_run
        self.mode_label.configure(text="TESTE SEM GASTAR (dry-run)" if dry else "MODO REAL: gastando skystones e gold",
                                  foreground="" if dry else ("#ff7070" if self.dark else "#c42b1c"))
        self.state_label.configure(text="Rodando")
        self.progress.configure(maximum=max(cfg.stop.max_refreshes or 1, 1), value=0)
        self.progress_label.configure(text=f"Refresh 0 / {cfg.stop.max_refreshes}")
        self.stat["balance"].configure(text=f"skystones {model.money(cfg.stop.initial_skystones)} · "
                                            f"gold {model.money(cfg.stop.initial_gold)}")
        for key in ("spent", "bought", "cancelled"):
            self.stat[key].configure(text="–")
        self.run_started = time.monotonic()
        self.tabs.select(self.session_tab)
        self.set_busy("Teste sem gastar rodando…" if dry else "Modo real rodando…")
        self.pause_btn.state(["!disabled"])
        self.stop_btn.state(["!disabled"])
        self.worker.start("run", run, cfg, v.preflight, self.control, self.events)

    def on_pause(self) -> None:
        if self.control and self.worker.busy:
            self.control.toggle_pause()
            self.tick_labels()

    def on_stop(self) -> None:
        if self.control and self.worker.busy:
            self.control.request_stop("botão Parar")
            self.stop_btn.state(["disabled"])
            self.pause_btn.state(["disabled"])
            self.state_label.configure(text="Parando… (termina no próximo ponto seguro e cancela diálogos abertos)")

    def on_close(self) -> None:
        if not self.worker.busy:
            self.shutdown()
            return
        if self.worker.task == "run":
            if not messagebox.askyesno("Fechar", "O bot está rodando. Parar o bot e fechar?", parent=self.root):
                return
            self.on_stop()
        self.closing = True
        self.busy_label.configure(text="Fechando quando o bot parar…")

    def shutdown(self) -> None:
        logging.getLogger("secret_shop_bot").removeHandler(self._log_handler)
        self.root.destroy()

    # --- events ----------------------------------------------------------------------------------
    def pump(self) -> None:
        self.root.after(100, self.pump)  # first, so a modal dialog opened below doesn't stop the log
        lines, finished = [], []
        try:
            for _ in range(2000):
                ev = self.events.get_nowait()
                if ev[0] == "log":
                    lines.append((ev[1], ev[2]))
                elif ev[0] == "status":
                    self.show_status(ev[1])
                else:
                    finished.append(ev)
        except queue.Empty:
            pass
        if lines:
            self.logview.add(lines)
        for kind, task, payload in finished:
            if self.closing:
                self.shutdown()
                return
            if kind == "failed":
                if task == "run":
                    self.state_label.configure(text="Não começou")
                self.say("error", f"✖  {payload}. Veja o log abaixo.")
                self.set_idle()
            elif task == "verify":
                self.verified = payload
                self.after_verify(payload)
            elif task == "run":
                self.show_summary(payload)

    def tick(self) -> None:
        self.root.after(500, self.tick)
        self.tick_labels()

    def tick_labels(self) -> None:
        running = self.worker.busy and self.worker.task == "run"
        if running and self.run_started is not None:
            self.stat["elapsed"].configure(text=model.hms(time.monotonic() - self.run_started))
        if running and self.control and not self.control.stopping:
            paused = self.control.paused
            self.pause_btn.configure(text="▶  Retomar" if paused else "⏸  Pausar")
            self.state_label.configure(text="Pausado (Retomar ou " + self.run_cfg.stop.pause_key + ")" if paused
                                       else "Rodando")

    # --- rendering --------------------------------------------------------------------------------
    def show_verification(self, v: Verified) -> None:
        self.checks.delete(*self.checks.get_children())
        self._hints = {}
        first_problem = None
        for c in v.preflight.checks:
            iid = self.checks.insert("", "end", text=f"{ICONS[c.status]}  {c.label}", values=(c.message,),
                                     tags=(c.status,))
            if c.status != OK and first_problem is None:
                first_problem = iid
            self._hints[iid] = c
        if first_problem:
            self.checks.selection_set(first_problem)
            self.checks.see(first_problem)
        else:
            self.hint.configure(text="Tudo certo. Nada foi clicado no jogo.")
        self.image_path = v.image
        if v.check is not None and v.check.annotated is not None:
            from PIL import Image, ImageTk
            img = Image.fromarray(v.check.annotated[:, :, ::-1].copy())
            img.thumbnail((384, 216))
            self._photo = ImageTk.PhotoImage(img)
            self.image.configure(image=self._photo, text="")
            self.open_image_btn.state(["!disabled"])
        else:
            self._photo = None
            self.image.configure(image="", text="(sem imagem: a verificação parou antes da captura)")
            self.open_image_btn.state(["disabled"])

    def _show_hint(self) -> None:
        sel = self.checks.selection()
        c = self._hints.get(sel[0]) if sel else None
        if c is None:
            return
        text = f"{c.label}: {c.message}" if c.message else c.label
        self.hint.configure(text=text + (f"\nO que fazer: {c.hint}" if c.hint else ""))

    def show_status(self, st) -> None:
        self.session_dir = st.session_dir or self.session_dir
        total = st.max_refreshes or 0
        self.progress.configure(maximum=max(total, 1), value=st.refreshes)
        self.progress_label.configure(text=f"Refresh {st.refreshes} / {total or '∞'}")
        self.stat["balance"].configure(text=f"skystones {model.money(st.skystones)} · gold {model.money(st.gold)}"
                                            + ("  (simulado)" if st.dry_run else ""))
        self.stat["spent"].configure(text=f"skystones {model.money(st.skystones_spent)} · "
                                          f"gold {model.money(st.gold_spent)}" + ("  (simulado)" if st.dry_run else ""))
        self.stat["bought"].configure(text=", ".join(f"{n} ×{c}" for n, c in st.bought.items()) or "nenhum")
        self.stat["cancelled"].configure(text=str(st.dialogs_cancelled) if st.dry_run else "–")

    def show_summary(self, summary) -> None:
        from secret_shop_bot.runner import format_summary

        self.session_dir = summary.session_dir or self.session_dir
        self.report_dir = summary.debug_report
        self.summary.configure(text="\n".join(format_summary(summary, self.run_cfg)))
        if self.report_dir:
            self.report_btn.pack(side="left")
        if self.run_started is not None:
            self.stat["elapsed"].configure(text=model.hms(summary.elapsed_s))
        if not summary.clean_stop:
            self.state_label.configure(text="Parou por erro")
            self.say("error", f"✖  O bot parou por erro: {summary.reason}. "
                              "Detalhes em Abrir relatório de erro.")
        elif summary.dry_run and summary.ledger.refreshes >= 1:
            self.state_label.configure(text="Concluído")
            self.say("ok", f"✔  Teste concluído sem erro ({summary.reason}). Esta configuração está "
                           "validada: pode usar 3 · Rodar de verdade.")
        else:
            self.state_label.configure(text="Concluído")
            self.say("ok" if not summary.dry_run else "warn",
                     f"Sessão encerrada: {summary.reason}." if not summary.dry_run else
                     f"⚠  O teste parou antes do primeiro refresh ({summary.reason}); ele não conta como validação.")
        self.set_idle()

    # --- helpers ---------------------------------------------------------------------------------
    def open_path(self, path) -> None:
        if not path:
            return
        p = Path(path)
        if not p.exists() and not p.suffix:  # the runs folder before the first session
            p.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(p))  # noqa: S606 - opens a local folder/image the bot wrote
        except OSError as e:
            messagebox.showerror("Abrir", f"Não consegui abrir {p}: {e}", parent=self.root)

    def _callback_error(self, exc, value, tb) -> None:
        log.error("erro na interface", exc_info=(exc, value, tb))
        messagebox.showerror("Erro", f"{exc.__name__}: {value}\n\nDetalhes no log.", parent=self.root)


def ask_real(root: tk.Tk, lines: list[str], dry_done: bool, dark: bool) -> str:
    """Real-mode confirmation. Returns "run", "test" (do the dry-run first) or "cancel"."""
    win = tk.Toplevel(root)
    win.title("Confirmar modo real")
    win.transient(root)
    win.resizable(False, False)
    result = {"value": "cancel"}
    frame = ttk.Frame(win, padding=20)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Modo real: o bot vai GASTAR skystones e gold", font=("Segoe UI Semibold", 13),
              foreground="#ff7070" if dark else "#c42b1c").pack(anchor="w", pady=(0, 10))
    for ln in lines:
        warn = ln.startswith("ATENÇÃO")
        ttk.Label(frame, text=ln, wraplength=520, justify="left",
                  foreground=("#e8b931" if dark else "#9a6700") if warn else "").pack(anchor="w", pady=1)
    if not dry_done:
        ttk.Label(frame, text="⚠  Você ainda não rodou o teste sem gastar com esta configuração.",
                  foreground="#e8b931" if dark else "#9a6700", wraplength=520,
                  font=("Segoe UI Semibold", 10)).pack(anchor="w", pady=(10, 0))
    btns = ttk.Frame(frame)
    btns.pack(anchor="e", pady=(18, 0))

    def choose(value: str) -> None:
        result["value"] = value
        win.destroy()

    if not dry_done:
        ttk.Button(btns, text="Fazer o teste primeiro", style="Accent.TButton",
                   command=lambda: choose("test")).pack(side="left", padx=(0, 8))
        ttk.Button(btns, text="Rodar mesmo assim", command=lambda: choose("run")).pack(side="left", padx=(0, 8))
    else:
        ttk.Button(btns, text="Sim, começar", style="Accent.TButton",
                   command=lambda: choose("run")).pack(side="left", padx=(0, 8))
    ttk.Button(btns, text="Cancelar", command=lambda: choose("cancel")).pack(side="left")
    win.bind("<Escape>", lambda e: choose("cancel"))
    win.protocol("WM_DELETE_WINDOW", lambda: choose("cancel"))
    win.update_idletasks()
    x = root.winfo_rootx() + (root.winfo_width() - win.winfo_width()) // 2
    y = root.winfo_rooty() + (root.winfo_height() - win.winfo_height()) // 3
    win.geometry(f"+{max(x, 0)}+{max(y, 0)}")
    win.grab_set()
    win.focus_set()
    root.wait_window(win)
    return result["value"]


# --- startup ---------------------------------------------------------------------------------------
def windows_uses_dark_theme() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def dark_title_bar(root: tk.Tk, dark: bool) -> None:
    """Windows 10 20H1+ / 11: match the title bar to the theme. Harmless where unsupported."""
    try:
        import ctypes
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        value = ctypes.c_int(1 if dark else 0)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="secret-shop-bot-gui", description="Interface do Secret Shop Bot")
    p.add_argument("--config", default="config.yaml", help="caminho do config.yaml")
    p.add_argument("--theme", choices=["auto", "dark", "light"], default="auto")
    args = p.parse_args(argv)

    from secret_shop_bot.config import ConfigError, load_config
    from secret_shop_bot.core import win32
    from secret_shop_bot.gui.vendor import sv_ttk

    win32.enable_dpi_awareness()  # before any window exists, so the game's coordinates are physical pixels
    root = tk.Tk()
    root.withdraw()
    dark = windows_uses_dark_theme() if args.theme == "auto" else args.theme == "dark"
    sv_ttk.set_theme("dark" if dark else "light", root)
    try:
        cfg = load_config(args.config)
    except ConfigError as e:
        messagebox.showerror("Secret Shop Bot", f"O arquivo de configuração tem um problema:\n\n{e}")
        root.destroy()
        return 2
    App(root, cfg, dark, args.config)
    root.deiconify()
    dark_title_bar(root, dark)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
