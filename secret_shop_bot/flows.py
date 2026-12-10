"""Phase 4: actions and flows on the Secret Shop (plan sections 4.6, 5.1–5.3).

Every click is preceded by a check that the expected screen is showing. In dry-run the buttons that
spend resources (the dialog's Buy and the refresh Confirm) are blocked at the lowest level.
"""
from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Callable

import numpy as np

from secret_shop_bot.core.audit import Audit
from secret_shop_bot.core.control import Control, StopRequested
from secret_shop_bot.core.humanize import Humanizer
from secret_shop_bot.vision.base import Detection, Detector
from secret_shop_bot.vision.layout import Layout
from secret_shop_bot.vision.scroll import moved, region_diff, vertical_shift

log = logging.getLogger(__name__)

SPENDING_BUTTONS = {"buy_dialog_buy", "refresh_dialog_confirm"}
CANCEL_BUTTONS = {"buy_dialog_cancel", "refresh_dialog_cancel"}


class UnexpectedScreen(RuntimeError):
    def __init__(self, expected: str, got: str, screenshot=None):
        super().__init__(f"tela inesperada: esperado '{expected}', encontrado '{got}'")
        self.expected, self.got, self.screenshot = expected, got, screenshot


class DryRunViolation(RuntimeError):
    pass


@dataclass
class BuyResult:
    item: str
    outcome: str          # dry_run | bought | mismatch | not_confirmed
    detail: str = ""


@dataclass
class ScanResult:
    views: int = 0
    scrolled_px: int = 0
    reached_end: bool = False
    seen: list[tuple[str, bool]] = field(default_factory=list)   # (item, available) per unique row
    purchases: list[BuyResult] = field(default_factory=list)
    frame: np.ndarray | None = None  # last frame of the scan (after its purchases): for reading the balance


class ShopBot:
    POLL_S = 0.05
    DIALOG_TIMEOUT_S = 5.0
    # After a click, if the screen stays identical to before it for this long, the game ignored the
    # click: click again. (Live: the game visibly reacts in ~0.1-0.3s; a dialog fades in by ~0.3s.)
    NO_REACTION_S = 0.6
    # Full-frame mean diff below this = "nothing happened". Measured live: untouched dialog 0.7,
    # Refresh press ripple 4.6, dialog opening 46.
    SAME_SCREEN_MAX_DIFF = 15.0
    STABLE_FRAME_TIMEOUT_S = 1.5
    SETTLE_TIMEOUT_S = 10.0
    STABLE_MAX_DIFF = 3.0      # list ROI mean diff between two grabs to call the screen settled
    ROW_HEIGHT_PX = 150        # one shop row at 1280×720
    MAX_VIEWS = 40             # safety stop for a scan that never reaches the end
    NOTIFICATION_STILL_S = 4.0 # a "notification" that doesn't move for this long isn't one

    def __init__(self, cfg: SimpleNamespace, capturer, input_backend, detector: Detector,
                 audit: Audit, humanizer: Humanizer | None = None, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, control: Control | None = None):
        self.cfg = cfg
        self.control = control or Control()
        self.cap = capturer
        self.inp = input_backend
        self.det = detector
        self.audit = audit
        self.hz = humanizer or Humanizer(cfg.humanize)
        self.sleep = sleep
        self.clock = clock
        self.px_per_notch = float(cfg.input.wheel_px_per_notch)
        self.price_warning_logged = False
        # Called with each available target right before its buy flow; raise to veto (e.g. gold floor).
        self.before_buy: Callable[[Detection], None] | None = None
        # Called with each buy result as soon as it's known, so the ledger is right even if a later step fails.
        self.on_purchase: Callable[[BuyResult], None] | None = None
        # For the debug report: recent frames and actions, and the scan position.
        self.recent_frames: deque[tuple[str, str, np.ndarray]] = deque(maxlen=15)
        self.actions: deque[str] = deque(maxlen=60)
        self.scan_pos = 0
        self._frame_label = ""

    # --- primitives ---------------------------------------------------------------
    def grab(self) -> np.ndarray:
        frame = self.cap.grab()
        # Keep a frame only when it differs from the last kept one, so the buffer covers more history.
        last = self.recent_frames[-1][2] if self.recent_frames else None
        if (last is None or last.shape != frame.shape
                or region_diff(last, frame, (0, 0, frame.shape[1], frame.shape[0])) > 1.0):
            stamp = time.strftime("%H-%M-%S") + f"_{int(time.time() * 1000) % 1000:03d}"
            self.recent_frames.append((stamp, self._frame_label or "grab", frame))
        return frame

    def trace(self, msg: str) -> None:
        self.actions.append(f"{time.strftime('%H:%M:%S')} {msg}")
        self._frame_label = msg.split(" ")[0][:20]
        log.debug("ação: %s", msg)

    def write_debug_report(self, reason: str, exc: BaseException | None = None, extra_state: dict | None = None):
        from secret_shop_bot.core.debug_report import write_report
        try:
            state = {"iteration": self.audit.iteration, "refresh_no": self.audit.refresh_no,
                     "scan_pos_px": self.scan_pos, "px_per_notch_estimate": round(self.px_per_notch, 1),
                     "dry_run": self.cfg.dry_run, **(extra_state or {})}
            frames = list(self.recent_frames)
            try:
                frames.append((time.strftime("%H-%M-%S"), "final", self.cap.grab()))
            except Exception:
                pass
            return write_report(self.audit.dir / "errors", reason, frames, self.det, list(self.actions),
                                self.audit.recent_log(), state, self.cfg, exc)
        except Exception:
            log.exception("falha ao escrever o relatório de erro")
            return None

    def layout(self, frame: np.ndarray) -> Layout:
        h, w = frame.shape[:2]
        return Layout.for_frame(w, h)

    def pause(self) -> None:
        self.wait(self.hz.action_delay_s())

    def checkpoint(self) -> None:
        """Safe point before any action: honours pause (blocks) and stop (raises)."""
        while self.control.paused and not self.control.stopping:
            self.sleep(0.2)
        if self.control.stopping:
            raise StopRequested(self.control.stop_reason)

    def wait(self, seconds: float) -> None:
        """Sleep that stays responsive to stop/pause (pause time doesn't count)."""
        end = self.clock() + seconds
        while True:
            self.checkpoint()
            left = end - self.clock()
            if left <= 0:
                return
            self.sleep(min(left, 0.2))

    def cleanup(self) -> None:
        """After a stop: close any dialog the bot left open (Cancel only), so the game is left on the shop."""
        try:
            frame = self.grab()
            kind = self.det.screen_kind(frame)
            cancel = {"buy_dialog": "buy_dialog_cancel", "refresh_dialog": "refresh_dialog_cancel"}.get(kind)
            if cancel:
                log.warning("fechando o diálogo aberto (%s) com Cancel", kind)
                self.advance(lambda f: self._click(cancel, f), self._is("shop"), "shop", before=frame)
        except Exception:
            log.exception("falha ao limpar a tela após a parada")

    def wait_for(self, predicate: Callable[[np.ndarray], bool], timeout: float) -> np.ndarray | None:
        deadline = self.clock() + timeout
        while True:
            frame = self.grab()
            if predicate(frame):
                return frame
            if self.clock() >= deadline:
                return None
            self.sleep(self.POLL_S)

    def expect(self, kind: str, timeout: float | None = None) -> np.ndarray:
        """Wait until screen_kind == kind; otherwise retry, then raise UnexpectedScreen with a screenshot."""
        timeout = self.DIALOG_TIMEOUT_S if timeout is None else timeout
        retries = self.cfg.stop.unexpected_screen_retries
        for attempt in range(retries + 1):
            frame = self.wait_for(lambda f: self.det.screen_kind(f) == kind, timeout)
            if frame is not None:
                return frame
            self.trace(f"esperava tela '{kind}', vendo '{self.det.screen_kind(self.grab())}' "
                       f"(tentativa {attempt + 1})")
            log.warning("esperava '%s' (tentativa %d/%d)", kind, attempt + 1, retries + 1)
        frame = self.grab()
        got = self.det.screen_kind(frame)
        shot = self.audit.screenshot(frame, "errors", f"expected_{kind}_got_{got}")
        self.audit.event("unexpected_screen", detail=f"esperado={kind} encontrado={got}", screenshot=shot)
        raise UnexpectedScreen(kind, got, shot)

    def settled_shop(self) -> np.ndarray:
        """Shop screen with no purchase notification and a list that stopped moving."""
        self.expect("shop")
        box = None
        prev = None
        stable_since = None
        deadline = self.clock() + self.SETTLE_TIMEOUT_S
        while self.clock() < deadline:
            frame = self.grab()
            box = box or self.layout(frame).roi("list")
            is_shop = self.det.screen_kind(frame) == "shop"
            stable = prev is not None and region_diff(prev, frame, box) <= self.STABLE_MAX_DIFF
            stable_since = (stable_since or self.clock()) if stable and is_shop else None
            if is_shop and stable:
                if not self.det.notification_visible(frame):
                    return frame
                # Real notifications animate and fade within ~3s. Something that looks like one but stays
                # perfectly still is not one (e.g. a row half under the top bar): don't wait forever.
                if self.clock() - stable_since >= self.NOTIFICATION_STILL_S:
                    shot = self.audit.screenshot(frame, "errors", "notification_ignored")
                    self.audit.event("notification_ignored", detail="'notificação' parada há "
                                     f"{self.NOTIFICATION_STILL_S:.0f}s; tratada como parte da loja",
                                     screenshot=shot)
                    log.warning("algo parecido com notificação ficou parado %.0fs; seguindo (screenshot %s)",
                                self.NOTIFICATION_STILL_S, shot)
                    return frame
            prev = frame
            self.sleep(0.25)
        frame = self.grab()
        shot = self.audit.screenshot(frame, "errors", "not_settled")
        self.audit.event("unexpected_screen", detail="a loja não estabilizou (notificação/animação)", screenshot=shot)
        raise UnexpectedScreen("shop estável", self.det.screen_kind(frame), shot)

    def click_box(self, box_xywh: tuple[int, int, int, int], what: str = "caixa") -> None:
        self.checkpoint()
        x, y = self.hz.click_point(*box_xywh)
        self.trace(f"clique {what} em ({x},{y}) caixa={box_xywh}")
        self.inp.click(x, y, hold_s=self.hz.hold_s())

    def click_button(self, name: str, frame: np.ndarray) -> None:
        if self.cfg.dry_run and name in SPENDING_BUTTONS:
            raise DryRunViolation(f"dry-run: clique em '{name}' bloqueado")
        if name in CANCEL_BUTTONS:
            # Backing out of a dialog is always allowed, even while stopping: it leaves the game clean.
            self._click(name, frame)
            return
        self.pause()
        self.checkpoint()  # last chance to stop right before e.g. confirming a purchase
        self._click(name, frame)

    def _click(self, name: str, frame: np.ndarray) -> None:
        x0, y0, x1, y1 = self.layout(frame).button(name)
        x, y = self.hz.click_point(x0, y0, x1 - x0, y1 - y0)
        self.trace(f"clique botão:{name} em ({x},{y})")
        self.inp.click(x, y, hold_s=self.hz.hold_s())

    def stable_frame(self, predicate: Callable[[np.ndarray], bool] | None = None,
                     timeout: float | None = None) -> np.ndarray:
        """A frame that stopped changing (e.g. a dialog done fading in), as fast as possible.
        Gives up after a short timeout and returns the latest frame."""
        timeout = self.STABLE_FRAME_TIMEOUT_S if timeout is None else timeout
        deadline = self.clock() + timeout
        prev = self.grab()
        while self.clock() < deadline:
            self.sleep(self.POLL_S)
            frame = self.grab()
            full = (0, 0, frame.shape[1], frame.shape[0])
            if region_diff(prev, frame, full) <= self.STABLE_MAX_DIFF and (predicate is None or predicate(frame)):
                return frame
            prev = frame
        return prev

    def advance(self, click: Callable[[np.ndarray], None], arrived: Callable[[np.ndarray], bool],
                expected: str, before: np.ndarray | None = None, timeout: float | None = None) -> np.ndarray:
        """Click and wait for the next screen. If the screen stays exactly as it was before the click
        (the game ignored it), click again, up to stop.unexpected_screen_retries times.

        Re-clicking only when *nothing* changed is what makes this safe for spending buttons: if the
        Confirm/Buy dialog is still there untouched, the previous click certainly did nothing.
        As soon as anything changes (a dialog fading in or out, a list loading), it only waits."""
        timeout = self.DIALOG_TIMEOUT_S if timeout is None else timeout
        retries = self.cfg.stop.unexpected_screen_retries
        if before is None:
            before = self.stable_frame()
        before_kind = self.det.screen_kind(before)
        full = (0, 0, before.shape[1], before.shape[0])
        for attempt in range(retries + 1):
            click(before)
            clicked_at = self.clock()
            reacted = False
            while True:
                frame = self.grab()
                if arrived(frame):
                    return frame
                if not reacted and (self.det.screen_kind(frame) != before_kind
                                    or region_diff(before, frame, full) > self.SAME_SCREEN_MAX_DIFF):
                    reacted = True
                elapsed = self.clock() - clicked_at
                if not reacted and elapsed >= self.NO_REACTION_S:
                    break  # ignored click: retry
                if elapsed >= timeout:
                    break
                self.sleep(self.POLL_S)
            if reacted or attempt == retries:
                break
            self.trace(f"clique sem efeito (tela igual após {self.NO_REACTION_S}s), esperava '{expected}'; "
                       f"tentativa {attempt + 2}")
            log.warning("clique sem efeito, esperava '%s' (tentativa %d/%d); clicando de novo",
                        expected, attempt + 2, retries + 1)
            self.audit.event("click_retry", detail=f"esperava {expected}; tentativa {attempt + 2}")
        frame = self.grab()
        got = self.det.screen_kind(frame)
        if got == before_kind and region_diff(before, frame, full) <= self.SAME_SCREEN_MAX_DIFF:
            got = f"{got} (sem mudança)"
        shot = self.audit.screenshot(frame, "errors", f"expected_{_slug(expected)}_got_{_slug(got)}")
        self.audit.event("unexpected_screen", detail=f"esperado={expected} encontrado={got}", screenshot=shot)
        raise UnexpectedScreen(expected, got, shot)

    def advance_button(self, name: str, to_kind: str, before: np.ndarray | None = None) -> np.ndarray:
        """Click a layout button and wait for screen kind `to_kind` (re-clicking ignored clicks)."""
        return self.advance(lambda f: self.click_button(name, f), self._is(to_kind), to_kind, before)

    def _is(self, kind: str) -> Callable[[np.ndarray], bool]:
        return lambda f: self.det.screen_kind(f) == kind

    def wheel(self, frame: np.ndarray, notches: int) -> None:
        """notches > 0 scrolls the list down (content moves up)."""
        self.checkpoint()
        x0, y0, x1, y1 = self.layout(frame).roi("list")
        # Somewhere in the middle of the list, away from the Buy buttons column.
        x, y = self.hz.click_point(x0 + 100, y0 + 100, (x1 - x0) // 2, (y1 - y0) - 200)
        self.trace(f"wheel {notches:+d} passos ({'desce' if notches > 0 else 'sobe'}) em ({x},{y})")
        self.inp.wheel(x, y, -notches)

    # --- scrolling ------------------------------------------------------------------
    def scroll_to_top(self, max_rounds: int = 12) -> None:
        still = 0
        for _ in range(max_rounds):
            before = self.settled_shop()
            self.wheel(before, -8)
            after = self.settled_shop()
            box = self.layout(after).roi("list")
            up = moved(before, after, box, direction=-1)
            self.trace(f"medido (topo): {up}px")
            if up == 0:
                still += 1
                if still >= 2:  # two tries without movement: really at the top
                    return
            else:
                still = 0
        raise UnexpectedScreen("topo da lista", "a lista não parou de subir")

    def scroll_down(self, frame: np.ndarray) -> tuple[int, np.ndarray]:
        """Scroll a random 55–75% of the visible list (rows overlap between views).
        Returns (pixels actually moved, new settled frame); 0 means the end of the list."""
        box = self.layout(frame).roi("list")
        list_h = box[3] - box[1]
        safe_max = list_h - self.ROW_HEIGHT_PX          # larger jumps could skip a row
        target = list_h * self.hz.rng.uniform(0.55, 0.75)
        notches = max(1, round(target / self.px_per_notch))

        self.wheel(frame, notches)
        after = self.settled_shop()
        shift = moved(frame, after, box, direction=+1)
        self.trace(f"medido: {shift}px após {notches} passos "
                   f"(comparação de região daria {vertical_shift(frame, after, box, +1)[0]}px)")
        if shift == 0:
            # Could be the end of the list, or a lost message: try once more with a small scroll.
            self.wheel(after, 2)
            again = self.settled_shop()
            shift = moved(frame, again, box, direction=+1)
            self.trace(f"medido (nova tentativa): {shift}px")
            after = again
            if shift == 0:
                return 0, after
        if shift > safe_max:
            log.warning("rolou %dpx (> %d seguro); voltando um pouco para não pular linhas", shift, safe_max)
            self.wheel(after, -2)
            back = self.settled_shop()
            shift = moved(frame, back, box, direction=+1) or shift
            after = back
        # Update the notch estimate only when the list wasn't stopped by its end.
        per_notch = shift / notches
        if 30 <= per_notch <= 120:
            self.px_per_notch = 0.7 * self.px_per_notch + 0.3 * per_notch
        return shift, after

    # --- flows ------------------------------------------------------------------------
    def buy_flow(self, target: Detection, frame: np.ndarray) -> BuyResult:
        """Plan 5.2. In dry-run: open the dialog, verify the item, press Cancel."""
        self.audit.event("target_found", target.name, target.confidence_template,
                         screenshot=self.audit.screenshot(frame, "purchases", f"{_slug(target.name)}_before"))
        self.pause()
        self.advance(lambda f: self.click_box(target.buy_box, f"Buy da linha {target.name}"),
                     self._is("buy_dialog"), "buy_dialog", before=frame)
        dialog = self.stable_frame(self._is("buy_dialog"))
        shot = self.audit.screenshot(dialog, "purchases", f"{_slug(target.name)}_dialog")

        item, score = self.det.dialog_item(dialog)
        if item != target.name:
            self.audit.event("dialog_mismatch", target.name, score, f"diálogo mostra {item!r}", shot)
            self.advance_button("buy_dialog_cancel", "shop", dialog)
            return BuyResult(target.name, "mismatch", f"diálogo mostrava {item!r} ({score:.3f})")
        self._check_price(target, dialog)

        if self.cfg.dry_run:
            self.audit.event("dry_run_buy", target.name, score, "item confere; Cancel", shot)
            self.advance_button("buy_dialog_cancel", "shop", dialog)
            return BuyResult(target.name, "dry_run", "item confere no diálogo; cancelado")

        self.advance_button("buy_dialog_buy", "shop", dialog)
        return self._confirm_purchase(target)

    def _check_price(self, target: Detection, dialog: np.ndarray) -> None:
        # Needs OCR (not built yet). Template mode relies on the item check above.
        if not self.price_warning_logged:
            log.warning("preço no diálogo não verificado: requer OCR (modo %s)", self.cfg.detection.mode)
            self.price_warning_logged = True

    def _confirm_purchase(self, target: Detection) -> BuyResult:
        """After confirming: wait for the notification to fade, then check the row went to 0/1."""
        frame = self.settled_shop()
        row_y = target.box[1]
        for attempt in range(2):
            rows = [d for d in self.det.find_targets(frame) if d.name == target.name and abs(d.box[1] - row_y) < 40]
            if rows and rows[0].available is False:
                shot = self.audit.screenshot(frame, "purchases", f"{_slug(target.name)}_after")
                self.audit.event("bought", target.name, rows[0].confidence_template, screenshot=shot)
                return BuyResult(target.name, "bought")
            self.sleep(1.0)
            frame = self.settled_shop()
        shot = self.audit.screenshot(frame, "errors", f"{_slug(target.name)}_not_confirmed")
        self.audit.event("purchase_not_confirmed", target.name, detail="linha não ficou 0/1", screenshot=shot)
        return BuyResult(target.name, "not_confirmed", "a linha não ficou 0/1 após a compra")

    def dialog_test(self) -> BuyResult | None:
        """Dry-run only: open the Buy dialog of an ordinary (non-target) available row and cancel it.
        Exercises the live dialog click positions when the shop has no available target."""
        if not self.cfg.dry_run:
            raise DryRunViolation("dialog_test só roda em dry-run")
        frame = self.settled_shop()
        targets = {d.buy_box for d in self.det.find_targets(frame)}
        rows = [r for r in self.det.find_rows(frame) if r.available and r.buy_box not in targets]
        if not rows:
            log.warning("teste de diálogo: nenhuma linha comum disponível nesta tela")
            return None
        row = rows[0]
        row.name = "(item comum)"
        self.pause()
        self.advance(lambda f: self.click_box(row.buy_box), self._is("buy_dialog"), "buy_dialog", before=frame)
        dialog = self.stable_frame(self._is("buy_dialog"))
        item, score = self.det.dialog_item(dialog)
        shot = self.audit.screenshot(dialog, "purchases", "dialog_test")
        self.advance_button("buy_dialog_cancel", "shop", dialog)
        outcome = "mismatch" if item is None else f"inesperado: reconheceu {item}"
        self.audit.event("dry_run_dialog_test", detail=f"diálogo abriu; item alvo? {item!r} ({score:.3f}); Cancel",
                         screenshot=shot)
        return BuyResult(row.name, outcome, f"diálogo reconhecido como {item!r} ({score:.3f}); cancelado")

    def refresh_flow(self) -> bool:
        """Plan 5.3. Returns True if the shop was refreshed (never in dry-run)."""
        frame = self.settled_shop()
        if self.cfg.audit.save_every_shop:
            self.audit.screenshot(frame, "shops", "before_refresh", jpeg=True)
        self.advance_button("refresh", "refresh_dialog", frame)
        dialog = self.stable_frame(self._is("refresh_dialog"))
        if self.cfg.dry_run:
            self.audit.event("dry_run_refresh", detail="diálogo de refresh abriu; Cancel",
                             screenshot=self.audit.screenshot(dialog, "shops", "refresh_dialog"))
            self.advance_button("refresh_dialog_cancel", "shop", dialog)
            return False
        box = self.layout(frame).roi("list")
        # Confirm is re-clicked only if the dialog stays untouched (see advance): never a double refresh.
        # Once the dialog closes, it waits for the new list instead.
        self.advance(lambda f: self.click_button("refresh_dialog_confirm", f),
                     lambda f: self.det.screen_kind(f) == "shop" and region_diff(frame, f, box) > 15,
                     "loja nova após refresh", before=dialog)
        self.audit.refresh_no += 1
        self.audit.event("refreshed")
        return True

    def hesitate(self) -> None:
        """Plan 6: an occasional extra scroll up and back before refreshing, like a person re-checking."""
        frame = self.settled_shop()
        n = self.hz.rng.randint(1, 3)
        self.wheel(frame, -n)
        self.wait(self.hz.action_delay_s())
        self.wheel(self.settled_shop(), n)
        self.settled_shop()

    def scan_shop(self, from_top: bool) -> ScanResult:
        """Plan 4.6: walk the list to the end, running buy_flow on every available target once."""
        if from_top:
            self.scroll_to_top()
        result = ScanResult()
        self.scan_pos = 0
        handled: set[tuple[str, int]] = set()
        seen: set[tuple[str, int]] = set()
        pos = 0
        frame = self.settled_shop()
        while result.views < self.MAX_VIEWS:
            result.views += 1
            acted = False
            for d in self.det.find_targets(frame):
                key = (d.name, round((pos + d.box[1]) / 50))
                if key not in seen and not any(k[0] == d.name and abs(k[1] - key[1]) <= 1 for k in seen):
                    seen.add(key)
                    result.seen.append((d.name, bool(d.available)))
                if not d.available or any(k[0] == d.name and abs(k[1] - key[1]) <= 1 for k in handled):
                    continue
                handled.add(key)
                if self.before_buy:
                    self.before_buy(d)
                bought = self.buy_flow(d, frame)
                result.purchases.append(bought)
                if self.on_purchase:
                    self.on_purchase(bought)
                acted = True
                break  # the screen changed: rescan this same view
            if acted:
                frame = self.settled_shop()
                continue
            if self.cfg.audit.save_every_shop:
                self.audit.screenshot(frame, "shops", f"view{result.views:02d}", jpeg=True)
            shift, frame = self.scroll_down(frame)
            if shift == 0 and pos == 0:
                # A shop always has more rows than fit on screen: "end of list" without having scrolled
                # at all means the scroll didn't reach the list. Try again before trusting it.
                log.warning("a lista não rolou a partir do topo; tentando de novo")
                self.wait(1.0)
                shift, frame = self.scroll_down(self.settled_shop())
                if shift == 0:
                    shot = self.audit.screenshot(frame, "errors", "list_wont_scroll")
                    self.audit.event("unexpected_screen", detail="a lista não rola", screenshot=shot)
                    raise UnexpectedScreen("lista rolável", "a lista não rolou a partir do topo", shot)
            if shift == 0:
                result.reached_end = True
                break
            pos += shift
            self.scan_pos = pos
            result.scrolled_px = pos
        result.frame = frame
        self.audit.event("scan_done", detail=f"views={result.views} px={pos} fim={result.reached_end} "
                                             f"alvos={result.seen}")
        return result


def _slug(name: str) -> str:
    return name.lower().replace(" ", "_")
