"""Interface: the rules (model), the worker thread and a smoke test of the window itself."""
import logging
import queue
import time
from types import SimpleNamespace

import numpy as np
import pytest

from secret_shop_bot.config import build_config
from secret_shop_bot.gui import model
from secret_shop_bot.gui.worker import Verified, Worker, attach_log
from secret_shop_bot.runner import Ledger, Status, Summary
from secret_shop_bot.session import FAIL, OK, WARN, Preflight


def values(**kw):
    base = dict(test_refreshes=5, real_refreshes=100, min_skystones=3000, min_gold=None,
                targets=["Covenant Bookmarks", "Mystic Medals"])
    base.update(kw)
    return model.FormValues(**base)


# --- model ---------------------------------------------------------------------------------
@pytest.mark.parametrize("text,expected", [("50", 50), (" 2.000.000 ", 2_000_000), ("1,500", 1500), ("", None)])
def test_parse_int_accepts_thousand_separators(text, expected):
    assert model.parse_int(text, "x", required=False) == expected


@pytest.mark.parametrize("text,kw", [("", {"required": True}), ("abc", {"required": False}),
                                      ("0", {"required": True, "minimum": 1}), ("-3", {"required": False})])
def test_parse_int_rejects(text, kw):
    with pytest.raises(model.FormError):
        model.parse_int(text, "Campo", **kw)


def test_effective_config_applies_the_form_without_touching_the_base():
    base = build_config({"detection": {"mode": "hybrid"}})
    cfg = model.effective_config(base, values(targets=["Mystic Medals"], input_backend="mouse_borrow"), dry_run=True)
    assert cfg.dry_run and cfg.stop.max_refreshes == 5 and cfg.detection.mode == "template"
    assert [t.name for t in cfg.targets] == ["Mystic Medals"] and cfg.input.backend == "mouse_borrow"
    assert cfg.stop.min_skystones == 3000 and cfg.stop.min_gold is None
    real = model.effective_config(base, values(), dry_run=False)
    assert not real.dry_run and real.stop.max_refreshes == 100
    assert base.detection.mode == "hybrid" and len(base.targets) == 2 and base.stop.max_refreshes is None


def test_effective_config_needs_a_target():
    with pytest.raises(model.FormError):
        model.effective_config(build_config(), values(targets=[]), dry_run=True)


def preflight(*items):
    pf = Preflight()
    for key, status, *blocking in items:
        pf.add(key, key, status, blocking=bool(blocking))
    return pf


def test_run_blockers_real_mode_also_needs_balance_and_hotkeys():
    pf = preflight(("window", OK), ("screen", OK), ("balance", FAIL), ("hotkeys", FAIL), ("dry_run", WARN))
    assert model.run_blockers(pf, real=False) == []
    assert [c.key for c in model.run_blockers(pf, real=True)] == ["balance", "hotkeys"]
    assert [c.key for c in model.run_blockers(preflight(("screen", FAIL)), real=False)] == ["screen"]
    assert [c.key for c in model.run_blockers(preflight(("window", FAIL, True)), real=True)] == ["window"]


def test_confirm_lines_show_balance_cost_floors_and_missing_floor_warning():
    cfg = model.effective_config(build_config(), values(real_refreshes=200), dry_run=False)
    cfg.stop.initial_gold, cfg.stop.initial_skystones = 41_250_000, 18_432
    text = "\n".join(model.confirm_lines(cfg, {"gold": "lido na tela"}))
    assert "41.250.000 (lido na tela)" in text and "18.432" in text
    assert "200 (até 600 skystones)" in text and "skystones abaixo de 3.000" in text
    assert "ATENÇÃO: sem piso de gold" in text
    assert "Covenant Bookmarks (184.000 gold); Mystic Medals (280.000 gold)" in text


# --- worker --------------------------------------------------------------------------------
def drain(q, until, timeout=5.0):
    got, end = [], time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            ev = q.get(timeout=0.05)
        except queue.Empty:
            continue
        got.append(ev)
        if until(ev):
            return got
    raise AssertionError(f"timeout; got {got}")


def test_worker_reports_result_and_logs_and_runs_one_task_at_a_time():
    q = queue.Queue()
    handler = attach_log(q)
    try:
        w = Worker(q)
        gate = __import__("threading").Event()

        def task(x):
            logging.getLogger("secret_shop_bot.flows").debug("dentro da tarefa")
            gate.wait(2)
            return x * 2

        assert w.start("t", task, 21)
        assert not w.start("outra", task, 1), "second task while busy must be refused"
        gate.set()
        evs = drain(q, lambda ev: ev[0] == "done")
        assert ("done", "t", 42) in evs
        assert any(ev[0] == "log" and ev[1] == logging.DEBUG and "dentro da tarefa" in ev[2] for ev in evs)
        w.join(1)
        assert not w.busy
    finally:
        logging.getLogger("secret_shop_bot").removeHandler(handler)


def test_worker_reports_failures():
    q = queue.Queue()
    w = Worker(q)
    w.start("t", lambda: 1 / 0)
    evs = drain(q, lambda ev: ev[0] == "failed")
    assert evs[-1][:2] == ("failed", "t") and "ZeroDivisionError" in evs[-1][2]


# --- window smoke test -----------------------------------------------------------------------
@pytest.fixture(scope="module")
def tk_root():
    # One Tk per process, like the real app: creating a second Tk() after destroying one is flaky on Windows.
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError as e:
        pytest.skip(f"sem display para o Tk: {e}")
    root.withdraw()
    from secret_shop_bot.gui.vendor import sv_ttk
    sv_ttk.set_theme("dark", root)
    yield root
    root.destroy()


@pytest.fixture
def app(tk_root, tmp_path):
    import tkinter as tk
    from secret_shop_bot.gui.app import App
    a = App(tk.Toplevel(tk_root), build_config({"audit": {"runs_dir": str(tmp_path / "runs")}}), dark=True)
    yield a
    a.shutdown()


def test_window_renders_verification_status_and_summary(app):
    pf = Preflight()
    pf.add("window", "Janela do jogo encontrada", OK, "'Epic Seven'")
    pf.add("screen", "Jogo na tela do Secret Shop", FAIL, "tela não reconhecida", "Abra o Secret Shop")
    pf.add("dry_run", "Teste sem gastar", WARN, "ainda não feito")
    check = SimpleNamespace(annotated=np.zeros((720, 1280, 3), np.uint8))
    app.pending = "test"
    app.events.put(("done", "verify", Verified(pf, check)))
    app.pump()
    assert len(app.checks.get_children()) == 3
    assert "Não dá para começar" in app.banner.cget("text") and "Abra o Secret Shop" in app.banner.cget("text")
    assert not app.worker.busy, "a failed screen check must not start the dry-run"

    app.run_cfg = model.effective_config(app.base, values(), dry_run=True)
    app.events.put(("status", Status(2, 1, 5, None, 1000, 0, 3, {}, 2, 10.0, True, "runs/x")))
    app.pump()
    assert app.progress_label.cget("text") == "Refresh 1 / 5" and app.session_dir == "runs/x"

    s = Summary("limite de refreshes atingido (5/5)", Ledger(None, 985, refreshes=5), 6, 30.0, True, True)
    app.events.put(("done", "run", s))
    app.pump()
    assert "Teste concluído sem erro" in app.banner.cget("text")
    assert "limite de refreshes" in app.summary.cget("text")


def test_dry_run_warning_follows_the_record(app):
    app.update_steps()
    assert "ainda não rodou o teste" in app.banner.cget("text")
    from secret_shop_bot.session import record_dry_run
    cfg = model.effective_config(app.base, app.read_form(quiet=True), dry_run=True)
    record_dry_run(cfg, Summary("ok", Ledger(None, None, refreshes=2), 3, 1.0, True, True))
    app.update_steps()
    assert "Teste sem gastar feito" in app.banner.cget("text")
    app.target_vars["Mystic Medals"].set(False)  # other targets = other configuration
    assert "ainda não rodou o teste" in app.banner.cget("text")


def test_save_as_default_writes_config_and_interface_prefs(tk_root, tmp_path):
    import shutil
    import tkinter as tk
    from pathlib import Path
    from secret_shop_bot.config import load_config
    from secret_shop_bot.gui.app import App

    cfg_path = tmp_path / "config.yaml"
    shutil.copy(Path(__file__).parent.parent / "config.example.yaml", cfg_path)
    a = App(tk.Toplevel(tk_root), load_config(cfg_path), dark=True, config_path=cfg_path)
    try:
        a.vars["real_refreshes"].set("150")
        a.vars["min_gold"].set("")
        a.vars["test_refreshes"].set("3")
        a.vars["gold"].set("999")                      # typed balance: never saved
        a.target_vars["Mystic Medals"].set(False)
        a.on_save()
        saved = load_config(cfg_path)
        assert (saved.stop.max_refreshes, saved.stop.min_gold) == (150, None)
        assert saved.stop.initial_gold is None and len(saved.targets) == 2
        assert a.base.stop.max_refreshes == 150 and "Salvo como padrão" in a.banner.cget("text")
    finally:
        a.shutdown()
    b = App(tk.Toplevel(tk_root), load_config(cfg_path), dark=True, config_path=cfg_path)
    try:
        assert b.vars["test_refreshes"].get() == "3" and b.vars["real_refreshes"].get() == "150"
        assert not b.target_vars["Mystic Medals"].get() and b.target_vars["Covenant Bookmarks"].get()
    finally:
        b.shutdown()
