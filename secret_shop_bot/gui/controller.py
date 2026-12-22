"""What the window does, without any window: the three steps, the session, saving, closing.

The page (ui/) asks for a snapshot with poll() a few times per second and draws it; every button calls one
method here. Nothing in this module knows about pywebview, so it is tested directly (tests/test_gui.py).

Rules kept from the Tk interface:
- every step first runs the preflight (never clicks) on the exact config the run will use;
- the real run is never blocked by a missing dry-run, only warned about (and asked again in the confirmation);
- one task at a time, on the Worker thread; Pause/Stop go through the session's Control.
"""
from __future__ import annotations

import base64
import io
import logging
import os
import queue
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable

from secret_shop_bot import __version__
from secret_shop_bot.gui import model
from secret_shop_bot.gui.worker import Verified, Worker, attach_log, run, verify
from secret_shop_bot.session import FAIL, OK, last_dry_run

log = logging.getLogger("secret_shop_bot")

MAX_LOG = 5000
STEPS = ("verify", "test", "real")
ART_FILES = ("fundo.webp", "fundo.gif", "fundo.png", "fundo.jpg")  # in arte/, next to config.yaml
ART_MAX_BYTES = 12_000_000
DRY_RUN_WARNING = "Você ainda não rodou o teste sem gastar com esta configuração. Recomendado antes do modo real."


class Controller:
    def __init__(self, base_cfg, config_path: str | Path = "config.yaml", on_quit: Callable[[], None] | None = None):
        self.base = base_cfg
        self.config_path = Path(config_path)
        self.on_quit = on_quit or (lambda: None)
        self.prefs = model.load_prefs(model.prefs_path(self.config_path))
        self.lock = threading.RLock()
        self.events: queue.Queue = queue.Queue()
        self._log_handler = attach_log(self.events)
        self.worker = Worker(self.events)

        self.logs: deque[tuple[int, int, str]] = deque(maxlen=MAX_LOG)   # (seq, levelno, line)
        self.seq = 0
        self.form_raw: dict = {}
        self._dry_cache: tuple[object, str | None] = (None, None)
        self.pending: str | None = None     # after the verification: None (only verify) | "test" | "real"
        self.run_cfg = None
        self.verified: Verified | None = None
        self.active: str | None = None      # step whose action is running
        self.active_text = ""
        self.banner: tuple[str, str] | None = None   # (kind, text) until the next action; None = dry-run state
        self.confirm: dict | None = None    # real-mode confirmation waiting for an answer
        self.close_prompt = False           # closing while the bot runs: waiting for an answer
        self.closing = False                # "stop and close" answered: quit when the session ends
        self.quitting = False
        self.notice: dict | None = None     # a message box for the page: {seq, title, text}
        self.tab: dict = {"name": "diagnostico", "seq": 0}
        self.image_seq = 0
        self._image_uri: str | None = None
        self.image_path: Path | None = None
        self.control = None
        self.session: dict | None = None
        self.run_started: float | None = None
        log.info("pronto. Abra o jogo na tela do Secret Shop e clique em Verificar agora")

    # --- for the page ----------------------------------------------------------------------------
    def initial(self) -> dict:
        s = self.base.stop
        chosen = self.prefs.get("targets")
        if chosen is not None and not set(chosen) & {t.name for t in self.base.targets}:
            chosen = None  # saved names no longer in config.yaml: start with everything checked
        blank = lambda v: "" if v is None else str(v)  # noqa: E731
        return {
            "version": __version__,
            "form": {
                "test_refreshes": str(self.prefs.get("test_refreshes", 5)),
                "real_refreshes": blank(s.max_refreshes),
                "min_skystones": blank(s.min_skystones),
                "min_gold": blank(s.min_gold),
                "targets": [t.name for t in self.base.targets if chosen is None or t.name in chosen],
                "backend": self.base.input.backend if self.base.input.backend in model.BACKENDS else "postmessage",
                "gold": "", "skystones": "",
            },
            "targets": [{"name": t.name, "price": t.expected_price} for t in self.base.targets],
            "backends": model.BACKENDS,
            "keys": {"panic": s.panic_key, "pause": s.pause_key},
        }

    def set_form(self, raw: dict) -> None:
        with self.lock:
            self.form_raw = dict(raw or {})

    def poll(self, since: int = 0) -> dict:
        """New log lines after `since` plus a snapshot of everything the page shows."""
        with self.lock:
            self._pump()
            logs = [list(e) for e in self.logs if e[0] > since]
            return {"logs": logs, "state": self._state()}

    def image(self) -> str | None:
        with self.lock:
            return self._image_uri

    def art(self) -> str | None:
        """The local artwork (arte/fundo.webp...) as a data URI, or None. Never shipped with the program."""
        folder = self.config_path.resolve().parent / "arte"
        for name in ART_FILES:
            p = folder / name
            if p.is_file():
                if p.stat().st_size > ART_MAX_BYTES:
                    log.warning("arte %s tem mais de %d MB; não foi usada", p, ART_MAX_BYTES // 1_000_000)
                    return None
                mime = {"webp": "image/webp", "gif": "image/gif", "png": "image/png"}.get(p.suffix[1:], "image/jpeg")
                return f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode("ascii")
        return None

    # --- actions -----------------------------------------------------------------------------------
    def start(self, step: str, raw: dict | None = None) -> dict:
        """A step button. Returns {"ok": bool, "error": str}; errors are about the form."""
        with self.lock:
            if step not in STEPS or self.worker.busy or self.confirm:
                return {"ok": False, "error": ""}
            if raw is not None:
                self.form_raw = dict(raw)
            purpose = None if step == "verify" else step
            try:
                values = model.form_from(self.form_raw)
                if purpose == "real" and values.real_refreshes is None:
                    raise model.FormError("Preencha quantos refreshes fazer no modo real (aba Configurações).")
                cfg = model.effective_config(self.base, values, dry_run=purpose != "real")
            except model.FormError as e:
                return {"ok": False, "error": str(e)}
            self.banner = None
            self.pending, self.run_cfg = purpose, cfg
            self._set_busy(step, "Verificando…")
            self._go_tab("diagnostico")
            self.worker.start("verify", verify, cfg, values.gold, values.skystones)
            return {"ok": True, "error": ""}

    def answer_confirm(self, choice: str) -> None:
        """Real-mode confirmation: "run", "test" (do the dry-run first) or "cancel"."""
        with self.lock:
            if not self.confirm:
                return
            self.confirm = None
            if choice == "run":
                self._start_session(self.verified)
            elif choice == "test":
                self._set_idle()
                self.start("test")
            else:
                log.info("modo real cancelado pelo usuário")
                self._set_idle()

    def pause(self) -> None:
        with self.lock:
            if self.control and self._running():
                self.control.toggle_pause()

    def stop(self) -> None:
        with self.lock:
            if self.control and self._running() and not self.control.stopping:
                self.control.request_stop("botão Parar")

    def save(self, raw: dict) -> dict:
        """'Salvar como padrão': shared values to config.yaml (comments kept), the rest to interface.json."""
        from secret_shop_bot.config import ConfigError, load_config
        from secret_shop_bot.config_edit import save_values

        with self.lock:
            try:
                values = model.form_from(raw)
            except model.FormError as e:
                return {"ok": False, "error": str(e)}
            if not values.targets:
                return {"ok": False, "error": "Marque pelo menos um item para comprar"}
            try:
                save_values(self.config_path, model.config_updates(values))
                self.base = load_config(self.config_path)
                self.prefs = model.prefs_from(values)
                model.save_prefs(model.prefs_path(self.config_path), self.prefs)
            except (ConfigError, OSError) as e:
                log.error("não consegui salvar a configuração: %s", e)
                return {"ok": False, "error": f"Não consegui salvar: {e}"}
            log.info("configuração salva como padrão em %s", self.config_path)
            self.form_raw = dict(raw)
            self._dry_cache = (None, None)  # the base config changed
            self.banner = ("ok", f"Salvo como padrão em {self.config_path.name}. Os arquivos .bat também "
                                 "passam a usar os refreshes, os pisos e o envio de cliques salvos.")
            return {"ok": True, "error": ""}

    def open(self, what: str) -> None:
        """Open a folder or file the bot wrote: runs | session | report | image."""
        with self.lock:
            path = {"runs": self.base.audit.runs_dir, "image": self.image_path,
                    "session": (self.session or {}).get("dir"), "report": (self.session or {}).get("report")}.get(what)
        if not path:
            return
        p = Path(path)
        if not p.exists() and not p.suffix:  # the runs folder before the first session
            p.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(p))  # noqa: S606 - a local folder/image the bot wrote
        except OSError as e:
            self._notify("Abrir", f"Não consegui abrir {p}: {e}")

    # --- closing -------------------------------------------------------------------------------------
    def request_close(self) -> bool:
        """The window's close button. True = close now; False = ask first (a session is running)."""
        with self.lock:
            if self.quitting:
                return True
            if self.closing:
                return False
            if self._running():
                self.close_prompt = True
                return False
            return True

    def answer_close(self, stop_and_close: bool) -> None:
        with self.lock:
            self.close_prompt = False
            if not stop_and_close:
                return
            if not self._running():
                self._quit()
                return
            self.closing = True
            self.stop()
            self.banner = ("info", "Fechando quando o bot parar…")

    def shutdown(self) -> None:
        logging.getLogger("secret_shop_bot").removeHandler(self._log_handler)

    # --- internals -------------------------------------------------------------------------------------
    def _running(self) -> bool:
        return self.worker.busy and self.worker.task == "run"

    def _quit(self) -> None:
        # On another thread: destroying the window raises its closing event on the UI thread, which calls
        # request_close() and needs the lock this thread may be holding.
        self.quitting = True
        self.shutdown()
        threading.Thread(target=self.on_quit, name="quit", daemon=True).start()

    def _notify(self, title: str, text: str) -> None:
        with self.lock:
            self.notice = {"seq": (self.notice or {}).get("seq", 0) + 1, "title": title, "text": text}

    def _go_tab(self, name: str) -> None:
        self.tab = {"name": name, "seq": self.tab["seq"] + 1}

    def _set_busy(self, step: str, text: str) -> None:
        self.active, self.active_text = step, text

    def _set_idle(self) -> None:
        self.active, self.active_text, self.pending = None, "", None

    def _pump(self) -> None:
        finished = []
        try:
            for _ in range(5000):
                ev = self.events.get_nowait()
                if ev[0] == "log":
                    self.seq += 1
                    self.logs.append((self.seq, ev[1], ev[2]))
                elif ev[0] == "status":
                    self._on_status(ev[1])
                else:
                    finished.append(ev)
        except queue.Empty:
            pass
        for kind, task, payload in finished:
            if kind == "failed":
                if task == "run" and self.session:
                    self.session["state"] = "Não começou"
                self.banner = ("error", f"{payload}. Veja o registro abaixo.")
                self._set_idle()
            elif task == "verify":
                self.verified = payload
                self._after_verify(payload)
            elif task == "run":
                self._on_summary(payload)
            if self.closing and not self.worker.busy:
                self._quit()
                return

    def _after_verify(self, v: Verified) -> None:
        self._image_from(v)
        purpose = self.pending
        if purpose is None:
            blockers = model.run_blockers(v.preflight, real=False)
            if blockers:
                b = blockers[0]
                self.banner = ("error", f"{b.label}: {b.message}. {b.hint}".rstrip(". ") + ".")
            else:
                nxt = "" if self._dry_done() else " Próximo passo: Teste sem gastar."
                self.banner = ("ok", "Sistema pronto." + nxt)
            self._set_idle()
            return
        real = purpose == "real"
        blockers = model.run_blockers(v.preflight, real=real)
        if blockers:
            b = blockers[0]
            self.banner = ("error", f"Não dá para começar. {b.label}: {b.message}. {b.hint}".rstrip(". ") + ".")
            self._set_idle()
            return
        if real:
            self.active_text = "Confirmando…"
            self.confirm = {"lines": model.confirm_lines(self.run_cfg, v.preflight.balance_sources),
                            "dry_done": bool(last_dry_run(self.run_cfg))}
            return
        self._start_session(v)

    def _start_session(self, v: Verified) -> None:
        from secret_shop_bot.core.control import Control

        cfg = self.run_cfg
        self.control = Control()
        self.run_started = time.monotonic()
        s = cfg.stop
        self.session = {
            "mode": "test" if cfg.dry_run else "real", "state": "Rodando", "refreshes": 0,
            "max": s.max_refreshes, "skystones": s.initial_skystones, "gold": s.initial_gold,
            "skystones_spent": 0, "gold_spent": 0, "bought": {t.name: 0 for t in cfg.targets},
            "cancelled": 0, "elapsed_s": 0.0, "summary": [], "finished": False, "dir": None, "report": None,
        }
        self._set_busy("test" if cfg.dry_run else "real", "Rodando…")
        self._go_tab("sessao")
        self.worker.start("run", run, cfg, v.preflight, self.control, self.events)

    def _on_status(self, st) -> None:
        if not self.session:
            return
        self.session.update(refreshes=st.refreshes, max=st.max_refreshes, skystones=st.skystones, gold=st.gold,
                            skystones_spent=st.skystones_spent, gold_spent=st.gold_spent,
                            cancelled=st.dialogs_cancelled, elapsed_s=st.elapsed_s,
                            dir=st.session_dir or self.session["dir"])
        for name, n in st.bought.items():
            self.session["bought"][name] = n

    def _on_summary(self, summary) -> None:
        from secret_shop_bot.runner import format_summary

        self._dry_cache = (None, None)  # a clean dry-run was just recorded
        s = self.session if self.session is not None else {}
        s.update(summary=format_summary(summary, self.run_cfg), finished=True, elapsed_s=summary.elapsed_s,
                 dir=summary.session_dir or s.get("dir"), report=summary.debug_report)
        self.run_started = None
        if not summary.clean_stop:
            s["state"] = "Parou por erro"
            self.banner = ("error", f"O bot parou por erro: {summary.reason}. Detalhes em Abrir relatório de erro.")
        elif summary.dry_run and summary.ledger.refreshes >= 1:
            s["state"] = "Concluído"
            self.banner = ("ok", f"Teste concluído sem erro ({summary.reason}). Esta configuração está validada: "
                                 "pode rodar de verdade.")
        elif summary.dry_run:
            s["state"] = "Concluído"
            self.banner = ("warn", f"O teste parou antes do primeiro refresh ({summary.reason}); "
                                   "ele não conta como validação.")
        else:
            s["state"] = "Concluído"
            self.banner = ("ok", f"Sessão encerrada: {summary.reason}.")
        self._set_idle()

    def _image_from(self, v: Verified) -> None:
        self.image_path = v.image
        self._image_uri = None
        if v.check is not None and getattr(v.check, "annotated", None) is not None:
            from PIL import Image
            img = Image.fromarray(v.check.annotated[:, :, ::-1].copy())
            img.thumbnail((960, 540))
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=85)
            self._image_uri = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        self.image_seq += 1

    def _dry_done(self) -> str | None:
        key = repr(sorted(self.form_raw.items()))
        if self._dry_cache[0] == key:
            return self._dry_cache[1]
        try:
            values = model.form_from(self.form_raw)
            done = last_dry_run(model.effective_config(self.base, values, dry_run=True)) if values.targets else None
        except model.FormError:
            done = None
        self._dry_cache = (key, done)
        return done

    def _verify_state(self) -> str | None:
        if self.verified is None:
            return None
        return FAIL if model.run_blockers(self.verified.preflight, real=False) else OK

    def _state(self) -> dict:
        dry = self._dry_done()
        v = self._verify_state()
        nxt = "verify" if v != OK else ("test" if not dry else "real")
        if self.banner:
            banner = {"kind": self.banner[0], "text": self.banner[1]}
        elif not dry:
            banner = {"kind": "warn", "text": DRY_RUN_WARNING}
        else:
            banner = {"kind": "ok", "text": f"Teste sem gastar feito com esta configuração em {dry}."}
        session = None
        if self.session is not None:
            session = dict(self.session)
            if self.run_started is not None:
                session["elapsed_s"] = time.monotonic() - self.run_started
            running = self._running()
            session["running"] = running
            session["paused"] = bool(running and self.control and self.control.paused)
            session["stopping"] = bool(running and self.control and self.control.stopping)
            if session["paused"]:
                session["state"] = f"Pausado (Retomar ou {self.base.stop.pause_key})"
            elif session["stopping"]:
                session["state"] = "Parando… (termina no próximo ponto seguro e cancela diálogos abertos)"
            session["elapsed"] = model.hms(session["elapsed_s"])
        checks = []
        if self.verified is not None:
            checks = [{"label": c.label, "status": c.status, "message": c.message, "hint": c.hint}
                      for c in self.verified.preflight.checks]
        return {
            "busy": self.worker.busy or self.confirm is not None,
            "active": self.active, "active_text": self.active_text,
            "verify": v, "dry_done": dry, "next": nxt,
            "banner": banner, "checks": checks, "image_seq": self.image_seq,
            "has_image": self._image_uri is not None, "session": session,
            "confirm": self.confirm, "close_prompt": self.close_prompt, "closing": self.closing,
            "notice": self.notice, "tab": self.tab,
        }
