#!/usr/bin/env python3
"""Deskclip -- a desktop companion in the spirit of the old Office Assistant. See SPEC.md.

    python deskclip.py                     run it (Windows; needs nothing beyond the standard library)
    python deskclip.py --annoyance 3       start at "Unbearable" instead of the saved/default level
    python deskclip.py --config mine.json  merge your own triggers on top of the shipped defaults
    python deskclip.py --check             open it, show one response, close itself after 4s, exit 0
    python deskclip.py --selftest          run every check in SPEC.md 7, no window, exit 0 only if all pass

Importing this module (selftest.py does) never opens a window or touches the OS -- everything that does is
inside main() or PetWindow, reached only when this file is run directly.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path

import engine
import nuclear
import osintegration
import paperclip

HERE = Path(__file__).resolve().parent
DEFAULT_CONFIG = HERE / "config" / "default-triggers.json"
STATE_PATH = HERE / "state.json"

MARGIN = 16    # from the screen edge
ANIM_MS = 90   # animation frame interval


def display_seconds(text: str) -> float:
    """SPEC 5.2: how long a response stays on screen, from its length alone. Pure -- no window needed."""
    return max(2.5, 0.4 + len(text) / 18.0)


def load_state() -> dict:
    """SPEC 6: {"annoyance": int}. Anything missing, unreadable, or out of range -> the default, never raises."""
    default = {"annoyance": 2}
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        level = data.get("annoyance")
        if isinstance(level, int) and level in engine.LEVEL_NAMES:
            return {"annoyance": level}
    except (OSError, json.JSONDecodeError, AttributeError):
        pass
    return default


def save_state(annoyance: int) -> None:
    """Best-effort; a failure to save is never fatal (SPEC 6)."""
    try:
        STATE_PATH.write_text(json.dumps({"annoyance": annoyance}), encoding="utf-8")
    except OSError:
        pass


class PetWindow(tk.Tk):
    def __init__(self, eng: engine.Engine, corner: str = "br", poll_seconds: float = 2.0,
                 check_seconds: float | None = None):
        super().__init__()
        self.eng = eng
        self.poll_ms = max(200, int(poll_seconds * 1000))
        self._current: engine.FireResult | None = None
        self._shown_at = 0.0
        self._min_dismiss_at = 0.0
        self._display_until = 0.0
        self._anim_t = 0
        self._wave_started: float | None = None
        self._after_ids: list[str] = []

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=paperclip.BG)
        self.width, height = paperclip.WINDOW_W, paperclip.WINDOW_H
        self.geometry(f"{self.width}x{height}+{self._corner_x(corner, self.width)}+{self._corner_y(corner, height)}")
        self.nuclear_controller: nuclear.NuclearSession | None = None

        self.canvas = tk.Canvas(self, width=self.width, height=height, bg=paperclip.BG, highlightthickness=0)
        self.canvas.pack()
        self.canvas.bind("<Button-1>", self._on_click)
        self.canvas.bind("<Double-Button-1>", self._on_double_click)
        self.canvas.bind("<Button-3>", self._on_right_click)

        self._draw()
        self._schedule(self.poll_ms, self._tick)
        self._schedule(ANIM_MS, self._animate)
        if check_seconds is not None:
            self._tick()  # fire once immediately so --check has something to show right away
            self._schedule(int(check_seconds * 1000), self._quit)

    # -- placement --------------------------------------------------------------------------------------
    def _corner_x(self, corner: str, width: int) -> int:
        sw = self.winfo_screenwidth()
        return MARGIN if corner in ("bl", "tl") else sw - width - MARGIN

    def _corner_y(self, corner: str, height: int) -> int:
        sh = self.winfo_screenheight()
        return MARGIN if corner in ("tl", "tr") else sh - height - MARGIN

    # -- scheduling (self-rescheduling via after(); no threads, per project convention) -----------------
    def _schedule(self, ms: int, fn) -> None:
        self._after_ids.append(self.after(ms, fn))

    def _tick(self) -> None:
        if not self.winfo_exists():
            return
        ctx = engine.Context(now=datetime.now(), idle_seconds=osintegration.idle_seconds(),
                              window_title=osintegration.foreground_window_title(),
                              clipboard_text=osintegration.clipboard_text(self))
        result = self.eng.tick(ctx)
        if result is not None:
            self._show(result)
        self._schedule(self.poll_ms, self._tick)

    def _animate(self) -> None:
        if not self.winfo_exists():
            return
        self._anim_t += 1
        now = time.monotonic()
        if self._current is not None and now >= self._display_until and now >= self._min_dismiss_at:
            self._current = None
        self._draw()
        self._schedule(ANIM_MS, self._animate)

    # -- interaction (SPEC 5.3) --------------------------------------------------------------------------
    def _on_click(self, _event) -> None:
        if self._current is not None and time.monotonic() >= self._min_dismiss_at:
            self._current = None
            self._draw()

    def _on_double_click(self, _event) -> None:
        if self.eng.triggers:
            self._show(self.eng.fire_manual())

    def _on_right_click(self, event) -> None:
        menu = tk.Menu(self, tearoff=False)
        level_menu = tk.Menu(menu, tearoff=False)
        level_var = tk.IntVar(value=self.eng.annoyance)
        for level, name in sorted(engine.LEVEL_NAMES.items()):
            level_menu.add_radiobutton(label=f"{name} ({level})", variable=level_var, value=level,
                                        command=lambda lv=level: self._set_annoyance(lv))
        menu.add_cascade(label="Annoyance level", menu=level_menu)
        menu.add_checkbutton(label="Paused", onvalue=True, offvalue=False,
                              variable=tk.BooleanVar(value=self.eng.paused), command=self._toggle_pause)
        menu.add_command(label="Say something", command=self._on_double_click)
        menu.add_separator()
        if self.nuclear_controller is None:
            menu.add_command(label="Nuclear option (do not use)", command=self._start_nuclear)
        else:
            menu.add_command(label="Attempt containment", command=self._attempt_containment)
        menu.add_separator()
        menu.add_command(label="Quit", command=self._quit)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _set_annoyance(self, level: int) -> None:
        self.eng.set_annoyance(level)
        save_state(level)

    def _toggle_pause(self) -> None:
        self.eng.set_paused(not self.eng.paused)

    def _start_nuclear(self) -> None:
        pool = [r for t in self.eng.triggers for r in t.responses]
        self.nuclear_controller = nuclear.launch(self, pool, on_ended=self._on_nuclear_ended)

    def _attempt_containment(self) -> None:
        if self.nuclear_controller is not None:
            self.nuclear_controller.attempt_containment()

    def _on_nuclear_ended(self) -> None:
        self.nuclear_controller = None

    def _quit(self) -> None:
        for aid in self._after_ids:
            try:
                self.after_cancel(aid)
            except tk.TclError:
                pass
        self.destroy()

    # -- showing a response -------------------------------------------------------------------------------
    def _show(self, result: engine.FireResult) -> None:
        self._current = result
        now = time.monotonic()
        self._shown_at = now
        self._display_until = now + display_seconds(result.text)
        self._min_dismiss_at = now + engine.LEVEL_3_MIN_DISPLAY if self.eng.annoyance == 3 else now
        if result.mood == "wave":
            self._wave_started = now
        self._draw()

    # -- drawing: delegates to paperclip.py, the one shared drawing implementation (SPEC 5.2, 9) -----------
    def _draw(self) -> None:
        wave_elapsed = None
        if self._wave_started is not None:
            wave_elapsed = time.monotonic() - self._wave_started
            if wave_elapsed >= 0.8:
                self._wave_started = None
                wave_elapsed = None
        text = self._current.text if self._current is not None else None
        paperclip.draw(self.canvas, self._anim_t, talking=self._current is not None,
                       wave_elapsed=wave_elapsed, text=text)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="A desktop companion. See SPEC.md.")
    p.add_argument("--annoyance", type=int, choices=sorted(engine.LEVEL_NAMES), default=None,
                   help="override the saved/default level for this run")
    p.add_argument("--config", action="append", default=[], metavar="PATH",
                   help="an extra trigger file merged on top of the defaults (repeatable)")
    p.add_argument("--no-default-config", action="store_true", help="skip config/default-triggers.json")
    p.add_argument("--corner", choices=("br", "bl", "tr", "tl"), default="br")
    p.add_argument("--poll-seconds", type=float, default=2.0)
    p.add_argument("--check", action="store_true",
                   help="open the window, show one response, close itself after 4s, exit 0")
    p.add_argument("--nuclear", action="store_true",
                   help="skip the single pet; launch straight into Nuclear mode (SPEC 9)")
    p.add_argument("--selftest", action="store_true", help="run the test suite, no window")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.selftest:
        import selftest
        return 0 if selftest.run() else 1

    paths = [] if args.no_default_config else [DEFAULT_CONFIG]
    paths += [Path(p) for p in args.config]
    if not paths:
        print("error: no config to load (used --no-default-config without any --config)", file=sys.stderr)
        return 2
    try:
        triggers = engine.load_triggers(paths)
    except engine.ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.nuclear:
        pool = [r for t in triggers for r in t.responses]
        root = tk.Tk()
        root.withdraw()
        nuclear.launch(root, pool)
        root.mainloop()
        return 0

    annoyance = args.annoyance if args.annoyance is not None else load_state()["annoyance"]
    eng = engine.Engine(triggers, annoyance=annoyance)
    window = PetWindow(eng, corner=args.corner, poll_seconds=args.poll_seconds,
                       check_seconds=4.0 if args.check else None)
    window.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
