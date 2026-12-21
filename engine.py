"""Deskclip -- the trigger engine (SPEC 2, 3). Pure and deterministic: everything it knows about the outside
world arrives as a Context built by the caller (deskclip.py, from osintegration.py, or a self-test by hand).
No OS calls, no GUI, no wall-clock reads of its own -- every "now" is whatever Context.now says.
"""
from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

TYPES = ("startup", "interval", "idle_seconds", "time_of_day", "window_title", "clipboard_match")
MOODS = ("idle", "wave")
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

# SPEC 3.3
LEVEL_NAMES = {0: "Muted", 1: "Occasional", 2: "Classic", 3: "Unbearable"}
LEVEL_MULTIPLIER = {0: None, 1: 3.0, 2: 1.0, 3: 0.34}  # None: level 0 fires nothing, multiplier is moot
LEVEL_3_MIN_DISPLAY = 4.0


class ConfigError(ValueError):
    """A trigger config file failed to validate (SPEC 3.7): message names the file, id/index, and problem."""


@dataclass
class Context:
    now: datetime
    idle_seconds: float = 0.0
    window_title: str = ""
    clipboard_text: str | None = None


@dataclass
class FireResult:
    trigger_id: str
    text: str
    mood: str


@dataclass
class Trigger:
    id: str
    type: str
    responses: list[str]
    mood: str = "idle"
    min_annoyance: int = 0
    cooldown_seconds: float = 60.0
    jitter_seconds: float = 0.0
    days: list[str] | None = None
    idle_seconds: float | None = None      # type == "idle_seconds"
    time: str | None = None                # type == "time_of_day", "HH:MM"
    pattern: str | None = None             # type in ("window_title", "clipboard_match")
    _compiled: re.Pattern | None = field(default=None, repr=False, compare=False)
    _time_parsed: tuple[int, int] | None = field(default=None, repr=False, compare=False)


def _validate(raw: dict, where: str) -> Trigger:
    """One trigger dict -> a validated Trigger, or ConfigError naming `where` (SPEC 3.1, 3.5)."""
    def fail(msg: str) -> None:
        raise ConfigError(f"{where}: {msg}")

    if not isinstance(raw.get("id"), str) or not raw["id"]:
        fail("missing or empty 'id'")
    tid = raw["id"]
    if raw.get("type") not in TYPES:
        fail(f"trigger '{tid}': 'type' must be one of {TYPES}, got {raw.get('type')!r}")
    responses = raw.get("responses")
    if not isinstance(responses, list) or not responses or not all(isinstance(r, str) and r for r in responses):
        fail(f"trigger '{tid}': 'responses' must be a non-empty list of non-empty strings")
    mood = raw.get("mood", "idle")
    if mood not in MOODS:
        fail(f"trigger '{tid}': 'mood' must be one of {MOODS}, got {mood!r}")
    min_annoyance = raw.get("min_annoyance", 0)
    if not isinstance(min_annoyance, int) or not (0 <= min_annoyance <= 3):
        fail(f"trigger '{tid}': 'min_annoyance' must be an integer 0-3")
    cooldown = raw.get("cooldown_seconds", 60.0)
    if not isinstance(cooldown, (int, float)) or cooldown < 0:
        fail(f"trigger '{tid}': 'cooldown_seconds' must be a non-negative number")
    jitter = raw.get("jitter_seconds", 0.0)
    if not isinstance(jitter, (int, float)) or jitter < 0:
        fail(f"trigger '{tid}': 'jitter_seconds' must be a non-negative number")
    days = raw.get("days")
    if days is not None:
        if not isinstance(days, list) or not all(d in WEEKDAYS for d in days):
            fail(f"trigger '{tid}': 'days' must be a list drawn from {WEEKDAYS}")

    trig = Trigger(id=tid, type=raw["type"], responses=list(responses), mood=mood,
                    min_annoyance=min_annoyance, cooldown_seconds=float(cooldown), jitter_seconds=float(jitter),
                    days=list(days) if days is not None else None)

    if trig.type == "idle_seconds":
        val = raw.get("idle_seconds")
        if not isinstance(val, (int, float)) or val <= 0:
            fail(f"trigger '{tid}': type 'idle_seconds' needs a positive number field 'idle_seconds'")
        trig.idle_seconds = float(val)
    elif trig.type == "time_of_day":
        val = raw.get("time")
        parsed = _parse_hhmm(val) if isinstance(val, str) else None
        if parsed is None:
            fail(f"trigger '{tid}': type 'time_of_day' needs a 'time' field as \"HH:MM\" (24h), got {val!r}")
        trig.time = val
        trig._time_parsed = parsed
    elif trig.type in ("window_title", "clipboard_match"):
        val = raw.get("pattern")
        if not isinstance(val, str) or not val:
            fail(f"trigger '{tid}': type '{trig.type}' needs a non-empty string field 'pattern'")
        try:
            trig._compiled = re.compile(val, re.IGNORECASE)
        except re.error as exc:
            fail(f"trigger '{tid}': 'pattern' does not compile as a regex: {exc}")
        trig.pattern = val

    return trig


def _parse_hhmm(text: str) -> tuple[int, int] | None:
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", text)
    return (int(m.group(1)), int(m.group(2))) if m else None


def load_triggers(paths: list[Path]) -> list[Trigger]:
    """SPEC 3.7: load and merge trigger files in order. Later files' triggers with a repeated id replace the
    earlier one in place (evaluation order stays the position of its first appearance); a repeated id within
    one file is an error."""
    order: list[str] = []
    by_id: dict[str, Trigger] = {}
    for path in paths:
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ConfigError(f"{path}: cannot read as JSON: {exc}") from exc
        entries = raw.get("triggers") if isinstance(raw, dict) else None
        if not isinstance(entries, list):
            raise ConfigError(f"{path}: must be a JSON object with a 'triggers' list")
        seen_here: set[str] = set()
        for i, entry in enumerate(entries):
            where = f"{path} (trigger #{i + 1})"
            if not isinstance(entry, dict):
                raise ConfigError(f"{where}: each trigger must be a JSON object")
            tid = entry.get("id")
            if isinstance(tid, str) and tid in seen_here:
                raise ConfigError(f"{path}: duplicate id '{tid}' within the same file")
            if isinstance(tid, str):
                seen_here.add(tid)
            trig = _validate(entry, where)
            if trig.id not in by_id:
                order.append(trig.id)
            by_id[trig.id] = trig
    return [by_id[tid] for tid in order]


@dataclass
class _RunState:
    next_eligible_at: datetime | None = None
    fired: bool = False                       # startup
    armed: bool = True                        # idle_seconds: True = allowed to fire (user has been active)
    last_fired_date: date | None = None       # time_of_day
    was_matching: bool = False                # window_title
    last_clipboard_text: str | None = None    # clipboard_match, sentinel-compared (None means "not seen yet")
    last_response: str | None = None


_UNSEEN = object()  # distinguishes "never looked at the clipboard" from "clipboard was None"


class Engine:
    def __init__(self, triggers: list[Trigger], annoyance: int = 2, paused: bool = False):
        if annoyance not in LEVEL_NAMES:
            raise ValueError(f"annoyance must be one of {sorted(LEVEL_NAMES)}")
        self.triggers = triggers
        self.annoyance = annoyance
        self.paused = paused
        self._state: dict[str, _RunState] = {t.id: _RunState() for t in triggers}
        self._clipboard_seen: dict[str, object] = {t.id: _UNSEEN for t in triggers}

    def set_annoyance(self, level: int) -> None:
        if level not in LEVEL_NAMES:
            raise ValueError(f"annoyance must be one of {sorted(LEVEL_NAMES)}")
        self.annoyance = level

    def set_paused(self, paused: bool) -> None:
        self.paused = paused

    def _pick_response(self, trig: Trigger, state: _RunState) -> str:
        choices = trig.responses
        if len(choices) > 1 and state.last_response in choices:
            choices = [r for r in choices if r != state.last_response]
        text = random.choice(choices)
        state.last_response = text
        return text

    def _next_cooldown(self, trig: Trigger) -> float:
        mult = LEVEL_MULTIPLIER[self.annoyance] or 1.0
        base = trig.cooldown_seconds * mult
        if trig.jitter_seconds:
            base += random.uniform(-trig.jitter_seconds, trig.jitter_seconds)
        return max(1.0, base)

    def tick(self, ctx: Context) -> FireResult | None:
        if self.paused:
            return None
        if self.annoyance == 0:
            return None
        weekday = WEEKDAYS[ctx.now.weekday()]
        for trig in self.triggers:
            state = self._state[trig.id]
            if trig.min_annoyance > self.annoyance:
                continue
            if trig.days is not None and weekday not in trig.days:
                continue
            on_cooldown = state.next_eligible_at is not None and ctx.now < state.next_eligible_at
            fire = self._check_type(trig, state, ctx, on_cooldown)
            if fire:
                text = self._pick_response(trig, state)
                state.next_eligible_at = ctx.now + timedelta(seconds=self._next_cooldown(trig))
                return FireResult(trigger_id=trig.id, text=text, mood=trig.mood)
        return None

    def _check_type(self, trig: Trigger, state: _RunState, ctx: Context, on_cooldown: bool) -> bool:
        """The type-specific condition (SPEC 3.5). Rearm bookkeeping for the edge-triggered types happens
        here regardless of cooldown/annoyance, so switching away-and-back or idling-then-active always
        re-arms even on a tick where the trigger itself isn't eligible to fire."""
        if trig.type == "startup":
            if state.fired:
                return False
            state.fired = True
            return True

        if trig.type == "interval":
            return not on_cooldown

        if trig.type == "idle_seconds":
            past = ctx.idle_seconds >= trig.idle_seconds
            if not past:
                state.armed = True
                return False
            if not state.armed:
                return False
            if on_cooldown:
                return False
            state.armed = False
            return True

        if trig.type == "time_of_day":
            hh, mm = trig._time_parsed
            reached = (ctx.now.hour, ctx.now.minute) >= (hh, mm)
            if state.last_fired_date == ctx.now.date():
                return False
            if not reached or on_cooldown:
                return False
            state.last_fired_date = ctx.now.date()
            return True

        if trig.type == "window_title":
            matches = bool(trig._compiled.search(ctx.window_title or ""))
            rising = matches and not state.was_matching
            state.was_matching = matches
            return rising and not on_cooldown

        if trig.type == "clipboard_match":
            seen_before = self._clipboard_seen[trig.id]
            changed = seen_before is _UNSEEN or seen_before != ctx.clipboard_text
            self._clipboard_seen[trig.id] = ctx.clipboard_text
            if not changed or ctx.clipboard_text is None:
                return False
            matches = bool(trig._compiled.search(ctx.clipboard_text))
            return matches and not on_cooldown

        raise AssertionError(f"unhandled trigger type: {trig.type}")  # _validate guarantees this can't happen

    def fire_manual(self) -> FireResult:
        """SPEC 3.6: ignore every gate, pick from the whole pool, touch no trigger's own state."""
        pool = [(t, r) for t in self.triggers for r in t.responses]
        trig, text = random.choice(pool)
        return FireResult(trigger_id=trig.id, text=text, mood=trig.mood)
