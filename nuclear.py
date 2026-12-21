"""Deskclip -- Nuclear mode (SPEC 9). A UI/orchestration layer on top of everything else: engine.py is
untouched, and the `normal` role (SPEC 9.2) draws no content of its own -- its pool is exactly the pool
Engine.fire_manual() already draws from (SPEC 3.6).

NuclearController is pure and GUI-free (ids, roles, and bookkeeping only), so it's unit-testable without a
window, the same way engine.py is; the Tk wiring (_SwarmWindow, _Scoreboard, launch()) is a thin shell around
it, reusing paperclip.py for everything drawn, the same way deskclip.py's own PetWindow does.
"""
from __future__ import annotations

import random
import tkinter as tk
from dataclasses import dataclass, field

import paperclip

CONCURRENT_CAP_DEFAULT = 6
TOTAL_BUDGET_DEFAULT = 15
EPILOGUE_CHANCE = 0.4          # "every so often" (GPT's phrase) -- not guaranteed, a surprise either way
EPILOGUE_DELAY_RANGE = (10.0, 20.0)
EPILOGUE_TEXT = "I think we got them."

# -- Roles (SPEC 9.2): one weighted roll per spawn, in this order ------------------------------------------
ROLE_WATCHER, ROLE_ORACLE, ROLE_ARGUER, ROLE_NORMAL = "watcher", "oracle", "arguer", "normal"
WATCHER_CHANCE = 0.12
ORACLE_CHANCE = 0.12
ARGUER_CHANCE = 0.15   # only ever rolled when something else will already be visible alongside it

USEFUL_LINES = [
    "Win+. opens the emoji picker -- it also has symbols and kaomoji, not just emoji.",
    "Ctrl+Shift+T reopens the browser tab you just closed. Works more than once.",
    "You can drag a file onto a pinned taskbar icon to open it in that app.",
    "Middle-click a taskbar icon to open a new window of that app instantly.",
    "Win+Shift+S takes a screenshot of just a region, straight to the clipboard.",
]
ARGUMENT_LINES = [
    "That one's wrong, by the way.",
    "I wouldn't trust what the other one just said.",
    "Don't listen to that one. I don't know why it's even here.",
    "For the record, I disagree with the previous statement.",
    "Citation needed, frankly.",
]

FAKE_FAIL_LIMIT = 2   # "Attempt containment" theatrically fails this many times, then is always real (SPEC 9.2)
# "It looks like you're trying to quit." -- GPT's line, via Steve, is the single most Clippy-coded way to
# open a fake failure, so every one of them leads with it (SPEC 9.2).
FAKE_FAIL_OPENER = "It looks like you're trying to quit."
FAKE_FAIL_MESSAGES_WITH_SPAWN = [
    "{n} more have appeared.",
    "Containment breach. {n} additional units detected.",
]
FAKE_FAIL_MESSAGES_NO_ROOM = [
    "(No idea why it didn't work. It just didn't.)",
    "Try again, I guess.",
]


@dataclass
class _Spawn:
    text: str | None   # None only for ROLE_WATCHER, which never shows a bubble (SPEC 9.2)
    role: str


@dataclass
class AttemptResult:
    """What one call to attempt_containment() did (SPEC 9.2): either real (succeeded, closed_ids non-empty
    or the event was already clear) or theatrical (not succeeded, 0-2 spawned_ids, a mocking message)."""
    succeeded: bool
    closed_ids: list[str]
    spawned_ids: list[str]
    message: str


@dataclass
class NuclearController:
    """Pure bookkeeping: which swarm ids exist, their roles and text, the shared spawn budget, the
    containment count, and how many containment attempts have been made. Takes no window, no clock of its
    own -- `rng` is injectable so the self-test is deterministic, never probabilistic."""
    pool: list[str]
    concurrent_cap: int = CONCURRENT_CAP_DEFAULT
    total_budget: int = TOTAL_BUDGET_DEFAULT
    rng: random.Random = field(default_factory=random.Random)
    _next_id: int = field(default=1, init=False, repr=False)
    _visible: dict[str, _Spawn] = field(default_factory=dict, init=False)
    spawned_count: int = field(default=0, init=False)
    contained_count: int = field(default=0, init=False)
    _containment_attempts: int = field(default=0, init=False)

    def _new_id(self) -> str:
        tid = f"n{self._next_id}"
        self._next_id += 1
        return tid

    def _choose_role(self) -> str:
        roll = self.rng.random()
        if roll < WATCHER_CHANCE:
            return ROLE_WATCHER
        roll -= WATCHER_CHANCE
        if roll < ORACLE_CHANCE:
            return ROLE_ORACLE
        roll -= ORACLE_CHANCE
        if roll < ARGUER_CHANCE and self._visible:
            return ROLE_ARGUER
        return ROLE_NORMAL

    def _pick_text(self, role: str) -> str | None:
        if role == ROLE_WATCHER:
            return None
        pool = {ROLE_ORACLE: USEFUL_LINES, ROLE_ARGUER: ARGUMENT_LINES}.get(role, self.pool)
        shown = {s.text for s in self._visible.values() if s.text is not None}
        choices = [r for r in pool if r not in shown] or list(pool)
        return self.rng.choice(choices)

    def _spawn(self, n: int) -> list[str]:
        n = max(0, min(n, self.total_budget - self.spawned_count, self.concurrent_cap - len(self._visible)))
        ids = []
        for _ in range(n):
            role = self._choose_role()
            tid = self._new_id()
            self._visible[tid] = _Spawn(text=self._pick_text(role), role=role)
            self.spawned_count += 1
            ids.append(tid)
        return ids

    def text_of(self, tid: str) -> str | None:
        return self._visible[tid].text

    def role_of(self, tid: str) -> str:
        return self._visible[tid].role

    def spawn_wave(self) -> list[str]:
        """The initial wave, up to concurrent_cap (SPEC 9.1)."""
        return self._spawn(self.concurrent_cap)

    def on_dismissed(self, tid: str) -> list[str]:
        """One was contained; returns 0-2 replacement ids, bounded by the remaining budget and the
        concurrent cap -- the event is therefore guaranteed to end (SPEC 9.1)."""
        if tid not in self._visible:
            return []
        del self._visible[tid]
        self.contained_count += 1
        return self._spawn(2)

    def _close_everything(self) -> AttemptResult:
        ids = list(self._visible)
        self.contained_count += len(ids)
        self._visible.clear()
        return AttemptResult(succeeded=True, closed_ids=ids, spawned_ids=[], message="")

    def attempt_containment(self) -> AttemptResult:
        """SPEC 9.2: the first FAKE_FAIL_LIMIT calls are theatrical (nothing closes, up to 2 more appear,
        a mocking message comes back); every call after that is the real thing, unconditionally."""
        if not self._visible:
            return AttemptResult(succeeded=True, closed_ids=[], spawned_ids=[], message="")
        self._containment_attempts += 1
        if self._containment_attempts <= FAKE_FAIL_LIMIT:
            spawned = self._spawn(2)
            if spawned:
                detail = self.rng.choice(FAKE_FAIL_MESSAGES_WITH_SPAWN).format(n=len(spawned))
            else:
                detail = self.rng.choice(FAKE_FAIL_MESSAGES_NO_ROOM)
            message = f"{FAKE_FAIL_OPENER} {detail}"
            return AttemptResult(succeeded=False, closed_ids=[], spawned_ids=spawned, message=message)
        return self._close_everything()

    def force_quit(self) -> list[str]:
        """Unconditional, never theatrical, doesn't count against FAKE_FAIL_LIMIT -- the deliberate asymmetry
        between the fiction of being trapped and actually trapping the user (SPEC 8, 9.1, 9.2)."""
        return self._close_everything().closed_ids

    @property
    def is_over(self) -> bool:
        return not self._visible and self.spawned_count >= self.total_budget

    def epilogue(self) -> tuple[float, str] | None:
        """Call once right after a REAL end (SPEC 9.1): "every so often", a one-shot delayed reappearance.
        None most of the time -- this is a surprise, not a reliable postscript."""
        if self.rng.random() >= EPILOGUE_CHANCE:
            return None
        delay = self.rng.uniform(*EPILOGUE_DELAY_RANGE)
        return delay, EPILOGUE_TEXT


# -- Tk wiring: thin, reuses paperclip.py for drawing, like deskclip.py's own PetWindow ---------------------

def _random_position(root: tk.Misc, rng: random.Random) -> tuple[int, int]:
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    w, h = paperclip.WINDOW_W, paperclip.WINDOW_H
    roll = rng.random()
    if roll < 0.10:  # occasionally, dead centre -- the worst possible moment
        return (sw - w) // 2, (sh - h) // 2
    if roll < 0.55:  # a corner
        x = rng.choice([16, sw - w - 16])
        y = rng.choice([16, sh - h - 16])
        return x, y
    # a random point along an edge
    if rng.random() < 0.5:
        return rng.randint(16, max(16, sw - w - 16)), rng.choice([16, sh - h - 16])
    return rng.choice([16, sw - w - 16]), rng.randint(16, max(16, sh - h - 16))


class _SwarmWindow(tk.Toplevel):
    """One swarm member: shows its role's text (or none, for a watcher), animates, and can be dismissed like
    the main pet -- but with no annoyance level of its own (Nuclear mode is independent of it) and no
    cooldown floor. Right-click offers both the themed "Attempt containment" and the always-real "Force
    quit" (SPEC 9.1/9.2) -- the escape hatch is reachable from every single one, not just the main pet."""

    def __init__(self, master: tk.Misc, session: "NuclearSession", tid: str, x: int, y: int):
        super().__init__(master)
        self.session = session
        self.tid = tid
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=paperclip.BG)
        self.geometry(f"{paperclip.WINDOW_W}x{paperclip.WINDOW_H}+{x}+{y}")
        self.canvas = tk.Canvas(self, width=paperclip.WINDOW_W, height=paperclip.WINDOW_H,
                                bg=paperclip.BG, highlightthickness=0)
        self.canvas.pack()
        self.canvas.bind("<Button-1>", lambda _e: session.dismiss(tid))
        self.canvas.bind("<Button-3>", self._show_menu)
        self._anim_t = 0
        self._animate()

    def _show_menu(self, event) -> None:
        menu = tk.Menu(self, tearoff=False)
        menu.add_command(label="Attempt containment", command=self.session.attempt_containment)
        menu.add_command(label="Force quit", command=self.session.force_quit)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _animate(self) -> None:
        if not self.winfo_exists():
            return
        self._anim_t += 1
        text = self.session.controller.text_of(self.tid)
        paperclip.draw(self.canvas, self._anim_t, talking=text is not None, text=text)
        self.after(90, self._animate)


class _Scoreboard(tk.Toplevel):
    def __init__(self, master: tk.Misc, total: int):
        super().__init__(master)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg="#20242e")
        self.geometry(f"320x30+{(self.winfo_screenwidth() - 320) // 2}+8")
        self.label = tk.Label(self, bg="#20242e", fg="#f4f4f4", font=("Segoe UI", 9, "bold"))
        self.label.pack(expand=True, fill="both")
        self._contained, self._total = 0, total
        self.update(0, total)

    def update(self, contained: int, total: int) -> None:
        self._contained, self._total = contained, total
        self.label.configure(text=f"CLIPPYS CONTAINED: {contained} / {total}")

    def flash_message(self, text: str, ms: int = 2200) -> None:
        """A theatrical "Attempt containment" failure message (SPEC 9.2), shown briefly in place of the
        count, which it then reverts to -- the count itself never lies, only this transient line does."""
        self.label.configure(text=text)
        self.after(ms, self._revert)

    def _revert(self) -> None:
        if self.winfo_exists():
            self.label.configure(text=f"CLIPPYS CONTAINED: {self._contained} / {self._total}")

    def finish(self) -> None:
        self.label.configure(text="CONTAINED.")
        self.after(1500, lambda: self.winfo_exists() and self.destroy())


class NuclearSession:
    """Owns one NuclearController plus the real windows for it; `on_ended` is called once, when the event
    (including any epilogue) is fully finished, so the caller (deskclip.py) can drop its reference."""

    def __init__(self, root: tk.Misc, pool: list[str], on_ended, concurrent_cap: int, total_budget: int,
                 rng: random.Random | None = None):
        self.root = root
        self.controller = NuclearController(pool, concurrent_cap, total_budget, rng or random.Random())
        self.on_ended = on_ended
        self.windows: dict[str, _SwarmWindow] = {}
        self.scoreboard = _Scoreboard(root, total_budget)
        for tid in self.controller.spawn_wave():
            self._open(tid)

    def _open(self, tid: str) -> None:
        x, y = _random_position(self.root, self.controller.rng)
        self.windows[tid] = _SwarmWindow(self.root, self, tid, x, y)

    def _close(self, tid: str) -> None:
        win = self.windows.pop(tid, None)
        if win is not None and win.winfo_exists():
            win.destroy()

    def dismiss(self, tid: str) -> None:
        self._close(tid)
        for new_id in self.controller.on_dismissed(tid):
            self._open(new_id)
        self.scoreboard.update(self.controller.contained_count, self.controller.total_budget)
        if self.controller.is_over:
            self._end()

    def attempt_containment(self) -> None:
        """SPEC 9.2: themed, may theatrically claim to fail (twice) before it is real."""
        result = self.controller.attempt_containment()
        for new_id in result.spawned_ids:
            self._open(new_id)
        for tid in result.closed_ids:
            self._close(tid)
        if result.succeeded:
            self.scoreboard.update(self.controller.contained_count, self.controller.total_budget)
            self._end()
        elif result.message:
            self.scoreboard.flash_message(result.message)

    def force_quit(self) -> None:
        """SPEC 9.1: unconditional, immediate, never theatrical -- the always-real way out."""
        for tid in self.controller.force_quit():
            self._close(tid)
        self.scoreboard.update(self.controller.contained_count, self.controller.total_budget)
        self._end()

    def _end(self) -> None:
        self.scoreboard.finish()
        epilogue = self.controller.epilogue()
        if epilogue is not None:
            delay, text = epilogue
            self.root.after(int(delay * 1000), lambda: self._show_epilogue(text))
        self.on_ended()

    def _show_epilogue(self, text: str) -> None:
        if not self.root.winfo_exists():
            return
        x, y = _random_position(self.root, self.controller.rng)
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=paperclip.BG)
        win.geometry(f"{paperclip.WINDOW_W}x{paperclip.WINDOW_H}+{x}+{y}")
        canvas = tk.Canvas(win, width=paperclip.WINDOW_W, height=paperclip.WINDOW_H,
                           bg=paperclip.BG, highlightthickness=0)
        canvas.pack()
        canvas.bind("<Button-1>", lambda _e: win.destroy())
        canvas.bind("<Button-3>", lambda _e: win.destroy())
        paperclip.draw(canvas, 0, talking=True, text=text)
        win.after(max(2500, int(len(text) / 18 * 1000)), lambda: win.winfo_exists() and win.destroy())


def launch(root: tk.Misc, pool: list[str], on_ended=lambda: None, concurrent_cap: int = CONCURRENT_CAP_DEFAULT,
           total_budget: int = TOTAL_BUDGET_DEFAULT, rng: random.Random | None = None) -> "NuclearSession":
    """Starts a Nuclear session and returns it (deskclip.py keeps this only to know whether one is running,
    and to call .attempt_containment() from the main pet's own menu, SPEC 9)."""
    return NuclearSession(root, pool, on_ended, concurrent_cap, total_budget, rng)
