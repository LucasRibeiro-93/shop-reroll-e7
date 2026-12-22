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


# --- controller (what the window does, without the window) ------------------------------------------
FORM = {"test_refreshes": "5", "real_refreshes": "100", "min_skystones": "3000", "min_gold": "",
        "targets": ["Covenant Bookmarks", "Mystic Medals"], "backend": "postmessage", "gold": "", "skystones": ""}


@pytest.fixture
def ctl(tmp_path):
    from secret_shop_bot.gui.controller import Controller
    c = Controller(build_config({"audit": {"runs_dir": str(tmp_path / "runs")}}), tmp_path / "config.yaml")
    c.set_form(FORM)
    yield c
    c.shutdown()


def finish(ctl, task, payload, kind="done"):
    """What the worker thread would put on the queue, then a poll."""
    ctl.events.put((kind, task, payload))
    return ctl.poll()["state"]


def test_initial_state_points_to_verify_and_warns_about_the_dry_run(ctl):
    st = ctl.poll()["state"]
    assert st["next"] == "verify" and not st["busy"] and st["active"] is None
    assert st["banner"]["kind"] == "warn" and "ainda não rodou o teste" in st["banner"]["text"]
    init = ctl.initial()
    assert init["form"]["test_refreshes"] == "5" and init["form"]["targets"] == ["Covenant Bookmarks", "Mystic Medals"]
    assert init["keys"] == {"panic": "Ctrl+F12", "pause": "Ctrl+F11"}


def test_poll_returns_only_new_log_lines(ctl):
    first = ctl.poll()["logs"]
    assert any("Verificar agora" in line[2] for line in first)
    logging.getLogger("secret_shop_bot.flows").warning("algo novo")
    new = ctl.poll(first[-1][0])["logs"]
    assert [ln[2].split(" ", 2)[-1].strip() for ln in new] == ["algo novo"] and new[0][1] == logging.WARNING


def test_form_errors_come_back_without_starting_anything(ctl):
    r = ctl.start("test", dict(FORM, test_refreshes="abc"))
    assert not r["ok"] and "Refreshes no teste" in r["error"] and not ctl.worker.busy
    r = ctl.start("real", dict(FORM, real_refreshes=""))
    assert not r["ok"] and "modo real" in r["error"]
    r = ctl.start("test", dict(FORM, targets=[]))
    assert not r["ok"] and "pelo menos um item" in r["error"]


def test_failed_verification_blocks_the_test_and_shows_the_hint(ctl):
    pf = Preflight()
    pf.add("window", "Janela do jogo encontrada", OK, "'Epic Seven'")
    pf.add("screen", "Jogo na tela do Secret Shop", FAIL, "tela não reconhecida", "Abra o Secret Shop")
    check = SimpleNamespace(annotated=np.zeros((720, 1280, 3), np.uint8))
    ctl.pending, ctl.active = "test", "test"
    st = finish(ctl, "verify", Verified(pf, check))
    assert [c["status"] for c in st["checks"]] == [OK, FAIL] and st["checks"][1]["hint"] == "Abra o Secret Shop"
    assert st["banner"]["kind"] == "error" and "Não dá para começar" in st["banner"]["text"]
    assert st["verify"] == FAIL and st["next"] == "verify" and st["active"] is None
    assert st["has_image"] and ctl.image().startswith("data:image/jpeg;base64,")
    assert not ctl.worker.busy, "a failed screen check must not start the dry-run"


def test_verification_ok_moves_to_the_test_step(ctl):
    pf = Preflight()
    pf.add("window", "Janela do jogo encontrada", OK)
    st = finish(ctl, "verify", Verified(pf, None))
    assert st["verify"] == OK and st["next"] == "test" and st["banner"]["kind"] == "ok"
    assert "Próximo passo: Teste sem gastar" in st["banner"]["text"] and not st["has_image"]


def test_real_mode_asks_for_confirmation_and_is_never_locked(ctl):
    pf = Preflight()
    pf.add("window", "Janela do jogo encontrada", OK)
    ctl.run_cfg = model.effective_config(ctl.base, model.form_from(FORM), dry_run=False)
    ctl.pending, ctl.active = "real", "real"
    st = finish(ctl, "verify", Verified(pf, None))
    assert st["confirm"] and st["confirm"]["dry_done"] is False and st["busy"]
    assert any("Refreshes: 100" in ln for ln in st["confirm"]["lines"])
    assert st["active_text"] == "Confirmando…"
    ctl.answer_confirm("cancel")
    st = ctl.poll()["state"]
    assert st["confirm"] is None and not st["busy"] and st["active"] is None


def test_session_progress_summary_and_dry_run_record(ctl):
    from secret_shop_bot.session import record_dry_run
    cfg = model.effective_config(ctl.base, model.form_from(FORM), dry_run=True)
    ctl.run_cfg = cfg
    ctl.session = {"mode": "test", "state": "Rodando", "refreshes": 0, "max": 5, "skystones": None, "gold": None,
                   "skystones_spent": 0, "gold_spent": 0, "bought": {"Covenant Bookmarks": 0, "Mystic Medals": 0},
                   "cancelled": 0, "elapsed_s": 0.0, "summary": [], "finished": False, "dir": None, "report": None}
    ctl.active = "test"
    ctl.events.put(("status", Status(2, 1, 5, None, 1000, 0, 3, {}, 2, 10.0, True, "runs/x")))
    st = ctl.poll()["state"]
    assert st["session"]["refreshes"] == 1 and st["session"]["dir"] == "runs/x" and st["session"]["cancelled"] == 2
    s = Summary("limite de refreshes atingido (5/5)", Ledger(None, 985, refreshes=5), 6, 30.0, True, True)
    record_dry_run(cfg, s)  # run_session does this before returning
    st = finish(ctl, "run", s)
    assert "Teste concluído sem erro" in st["banner"]["text"]
    assert any("limite de refreshes" in ln for ln in st["session"]["summary"])
    assert st["session"]["state"] == "Concluído" and st["active"] is None
    ctl.banner = None
    st = ctl.poll()["state"]
    assert st["dry_done"] and st["next"] == "verify", "dry-run recorded, but nothing verified in this window yet"
    ctl.set_form(dict(FORM, targets=["Mystic Medals"]))  # other targets = other configuration
    assert ctl.poll()["state"]["dry_done"] is None


def test_error_stop_offers_the_report(ctl):
    ctl.run_cfg = model.effective_config(ctl.base, model.form_from(FORM), dry_run=False)
    ctl.session = {"mode": "real", "state": "Rodando", "bought": {}, "dir": None, "report": None, "summary": [],
                   "elapsed_s": 0.0}
    s = Summary("tela inesperada", Ledger(None, None, refreshes=3), 3, 9.0, False, False, debug_report="runs/x/errors")
    st = finish(ctl, "run", s)
    assert st["banner"]["kind"] == "error" and st["session"]["report"] == "runs/x/errors"
    assert st["session"]["state"] == "Parou por erro"


def test_closing_while_running_asks_and_stops_first(ctl):
    gate = __import__("threading").Event()
    quit_called = __import__("threading").Event()
    ctl.on_quit = quit_called.set
    ctl.control = SimpleNamespace(stopping=False, paused=False, request_stop=lambda reason: gate.set())
    ctl.run_cfg = model.effective_config(ctl.base, model.form_from(FORM), dry_run=False)
    ctl.session = {"mode": "real", "state": "Rodando", "bought": {}, "dir": None, "report": None, "summary": [],
                   "elapsed_s": 0.0}
    stopped = Summary("parado pelo usuário", Ledger(None, None), 1, 1.0, False, True)
    ctl.worker.start("run", lambda: gate.wait(5) and stopped)
    assert ctl.request_close() is False and ctl.poll()["state"]["close_prompt"]
    ctl.answer_close(False)
    assert not ctl.poll()["state"]["close_prompt"] and not quit_called.is_set()
    assert ctl.request_close() is False
    ctl.answer_close(True)                       # stop and close: asks the session to stop...
    assert gate.is_set() and ctl.request_close() is False
    ctl.worker.join(2)
    ctl.poll()                                   # ...and quits when it has finished
    assert quit_called.wait(2) and ctl.request_close() is True


def test_close_without_a_session_is_immediate(ctl):
    assert ctl.request_close() is True


def test_save_as_default_writes_config_and_interface_prefs(tmp_path):
    import shutil
    from pathlib import Path
    from secret_shop_bot.config import load_config
    from secret_shop_bot.gui.controller import Controller

    cfg_path = tmp_path / "config.yaml"
    shutil.copy(Path(__file__).parent.parent / "config.example.yaml", cfg_path)
    a = Controller(load_config(cfg_path), cfg_path)
    try:
        r = a.save(dict(FORM, real_refreshes="150", min_gold="", test_refreshes="3", gold="999",
                        targets=["Covenant Bookmarks"]))
        assert r["ok"], r
        saved = load_config(cfg_path)
        assert (saved.stop.max_refreshes, saved.stop.min_gold) == (150, None)
        assert saved.stop.initial_gold is None and len(saved.targets) == 2   # typed balance never saved
        assert a.base.stop.max_refreshes == 150 and "Salvo como padrão" in a.poll()["state"]["banner"]["text"]
    finally:
        a.shutdown()
    b = Controller(load_config(cfg_path), cfg_path)
    try:
        f = b.initial()["form"]
        assert f["test_refreshes"] == "3" and f["real_refreshes"] == "150" and f["targets"] == ["Covenant Bookmarks"]
    finally:
        b.shutdown()


def test_art_is_optional_and_read_from_the_arte_folder(ctl, tmp_path):
    assert ctl.art() is None
    (tmp_path / "arte").mkdir()
    (tmp_path / "arte" / "fundo.webp").write_bytes(b"RIFF....WEBP")
    assert ctl.art().startswith("data:image/webp;base64,")


def test_page_assets_exist():
    from secret_shop_bot.gui.webapp import UI_DIR
    for name in ("index.html", "styles.css", "app.js", "icons.js", "fonts/RedHatText.woff2"):
        assert (UI_DIR / name).is_file(), name
    html = (UI_DIR / "index.html").read_text(encoding="utf-8")
    assert "http" not in html.replace("http-equiv", ""), "a página precisa funcionar sem internet"
