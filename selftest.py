"""Deskclip self-test (SPEC 7). No window, no real clock, no real OS calls, no real clipboard -- every check
builds Context/Trigger/Engine values directly and drives them by hand, or writes a temp JSON file to drive
engine.load_triggers(). Run via `python deskclip.py --selftest`.
"""
from __future__ import annotations

import json
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import deskclip
import engine
import nuclear
import osintegration

_bad = 0


def check(ok: bool, what: str) -> None:
    global _bad
    print(("PASS " if ok else "FAIL ") + what)
    _bad += (not ok)


def raw(**over) -> dict:
    """A minimal valid `interval` trigger dict, overridden by kwargs (deletes a key if its value is _OMIT)."""
    base = {"id": "t", "type": "interval", "responses": ["hi"]}
    for k, v in over.items():
        if v is _OMIT:
            base.pop(k, None)
        else:
            base[k] = v
    return base


_OMIT = object()


def write_config(tmp: Path, name: str, triggers: list[dict]) -> Path:
    path = tmp / name
    path.write_text(json.dumps({"triggers": triggers}), encoding="utf-8")
    return path


def weekday_name(d: datetime) -> str:
    return engine.WEEKDAYS[d.weekday()]


# -- 1. default config ---------------------------------------------------------------------------------

def test_default_config() -> None:
    triggers = engine.load_triggers([deskclip.DEFAULT_CONFIG])
    check(len(triggers) >= 6, f"default config: at least 6 triggers loaded ({len(triggers)})")
    types = {t.type for t in triggers}
    check(types == set(engine.TYPES), f"default config: all six types present ({sorted(types)})")


# -- 2. broken configs ----------------------------------------------------------------------------------

def test_broken_configs(tmp: Path) -> None:
    cases = [
        ("missing id", [raw(id=_OMIT)], "id"),
        ("empty responses", [raw(responses=[])], "responses"),
        ("bad type", [raw(type="nonsense")], "type"),
        ("bad window_title pattern", [raw(type="window_title", pattern="(unterminated")], "regex"),
        ("bad time_of_day time", [raw(type="time_of_day", time="25:99")], "time"),
        ("missing idle_seconds field", [raw(type="idle_seconds")], "idle_seconds"),
        ("min_annoyance out of range", [raw(min_annoyance=9)], "min_annoyance"),
        ("bad days entry", [raw(days=["Someday"])], "days"),
        ("duplicate id in one file", [raw(id="dup"), raw(id="dup")], "duplicate"),
    ]
    for label, entries, expect_word in cases:
        path = write_config(tmp, "broken.json", entries)
        try:
            engine.load_triggers([path])
            check(False, f"broken config rejected: {label}")
        except engine.ConfigError as exc:
            check(expect_word in str(exc).lower(), f"broken config rejected: {label} (message: {exc})")


# -- 3. merge-by-id -------------------------------------------------------------------------------------

def test_merge(tmp: Path) -> None:
    a = write_config(tmp, "a.json", [raw(id="a", responses=["A"]), raw(id="b", responses=["B-old"])])
    b = write_config(tmp, "b.json", [raw(id="b", responses=["B-new"]), raw(id="c", responses=["C"])])
    merged = engine.load_triggers([a, b])
    check([t.id for t in merged] == ["a", "b", "c"], f"merge: order is a,b,c ({[t.id for t in merged]})")
    by_id = {t.id: t for t in merged}
    check(by_id["b"].responses == ["B-new"], "merge: later file's 'b' replaces the earlier one")
    check(by_id["a"].responses == ["A"] and by_id["c"].responses == ["C"], "merge: a and c untouched/added")


# -- 4. per-type firing ---------------------------------------------------------------------------------

def solo_engine(trigger_dict: dict, annoyance: int = 2) -> engine.Engine:
    trig = engine._validate(trigger_dict, "test")
    return engine.Engine([trig], annoyance=annoyance)


def test_startup() -> None:
    eng = solo_engine(raw(type="startup"))
    ctx = engine.Context(now=datetime(2026, 1, 1, 9, 0))
    check(eng.tick(ctx) is not None, "startup: fires on the very first tick")
    check(eng.tick(ctx) is None, "startup: never fires again")


def test_interval() -> None:
    eng = solo_engine(raw(type="interval", cooldown_seconds=100, jitter_seconds=0))
    t0 = datetime(2026, 1, 1, 9, 0)
    check(eng.tick(engine.Context(now=t0)) is not None, "interval: fires when never fired before")
    check(eng.tick(engine.Context(now=t0)) is None, "interval: on cooldown immediately after")
    check(eng.tick(engine.Context(now=t0 + timedelta(seconds=99))) is None, "interval: still on cooldown at 99s")
    check(eng.tick(engine.Context(now=t0 + timedelta(seconds=101))) is not None, "interval: fires again at 101s")


def test_idle_seconds() -> None:
    eng = solo_engine(raw(type="idle_seconds", idle_seconds=60, cooldown_seconds=1))
    t0 = datetime(2026, 1, 1, 9, 0)
    step = lambda secs, idle: eng.tick(engine.Context(now=t0 + timedelta(seconds=secs), idle_seconds=idle))  # noqa: E731
    check(step(0, 0) is None, "idle_seconds: not idle yet, no fire")
    check(step(5, 70) is not None, "idle_seconds: rising edge past threshold fires")
    check(step(10, 80) is None, "idle_seconds: still idle, same session, no refire")
    check(step(15, 5) is None, "idle_seconds: user active again (below threshold): no fire, rearms")
    check(step(25, 65) is not None, "idle_seconds: idle again after activity: fires (rearmed, cooldown clear)")


def test_time_of_day() -> None:
    eng = solo_engine(raw(type="time_of_day", time="12:00", cooldown_seconds=30))
    d = datetime(2026, 1, 1)
    check(eng.tick(engine.Context(now=d.replace(hour=11, minute=59))) is None, "time_of_day: before the time")
    check(eng.tick(engine.Context(now=d.replace(hour=12, minute=0))) is not None, "time_of_day: at the time")
    check(eng.tick(engine.Context(now=d.replace(hour=12, minute=1))) is None, "time_of_day: not again same date")
    d2 = d + timedelta(days=1)
    check(eng.tick(engine.Context(now=d2.replace(hour=12, minute=5))) is not None, "time_of_day: fires next date")


def test_window_title() -> None:
    eng = solo_engine(raw(type="window_title", pattern="word", cooldown_seconds=1))
    t0 = datetime(2026, 1, 1, 9, 0)
    step = lambda secs, title: eng.tick(engine.Context(now=t0 + timedelta(seconds=secs), window_title=title))  # noqa: E731
    check(step(0, "Notepad") is None, "window_title: no match, no fire")
    check(step(1, "MS Word - doc.docx") is not None, "window_title: rising edge fires (case-insensitive)")
    check(step(2, "MS Word - doc.docx") is None, "window_title: still matching, no refire")
    check(step(3, "Notepad") is None, "window_title: switched away, rearms")
    check(step(10, "Back to Word") is not None, "window_title: rising edge again after cooldown clears")


def test_clipboard_match() -> None:
    eng = solo_engine(raw(type="clipboard_match", pattern="secret", cooldown_seconds=1))
    t0 = datetime(2026, 1, 1, 9, 0)
    step = lambda secs, text: eng.tick(engine.Context(now=t0 + timedelta(seconds=secs), clipboard_text=text))  # noqa: E731
    check(step(0, None) is None, "clipboard_match: no clipboard text, no fire")
    check(step(1, "my secret key") is not None, "clipboard_match: new matching text fires")
    check(step(2, "my secret key") is None, "clipboard_match: unchanged text does not refire")
    check(step(3, "something else") is None, "clipboard_match: changed but non-matching text: no fire")
    check(step(10, "another secret") is not None, "clipboard_match: changed and matching again: fires")


# -- 5. annoyance table ---------------------------------------------------------------------------------

def test_annoyance_level_zero_mutes_everything() -> None:
    eng = solo_engine(raw(min_annoyance=0, cooldown_seconds=1), annoyance=0)
    ctx = engine.Context(now=datetime(2026, 1, 1))
    check(eng.tick(ctx) is None, "annoyance 0: even an eligible trigger never fires")


def test_annoyance_multiplier(level: int, expected_multiplier: float) -> None:
    base_cooldown = 100.0
    eng = solo_engine(raw(cooldown_seconds=base_cooldown, jitter_seconds=0), annoyance=level)
    t0 = datetime(2026, 1, 1)
    check(eng.tick(engine.Context(now=t0)) is not None, f"annoyance {level}: initial fire")
    just_before = t0 + timedelta(seconds=base_cooldown * expected_multiplier - 1)
    just_after = t0 + timedelta(seconds=base_cooldown * expected_multiplier + 1)
    check(eng.tick(engine.Context(now=just_before)) is None,
          f"annoyance {level}: still on cooldown just before x{expected_multiplier}")
    check(eng.tick(engine.Context(now=just_after)) is not None,
          f"annoyance {level}: fires again just after x{expected_multiplier}")


def test_min_annoyance_gating() -> None:
    for level in (0, 1, 3):
        eng = solo_engine(raw(min_annoyance=2, cooldown_seconds=1), annoyance=level)
        ctx = engine.Context(now=datetime(2026, 1, 1))
        fired = eng.tick(ctx) is not None
        check(fired == (level >= 2), f"min_annoyance=2 at level {level}: {'fires' if level >= 2 else 'blocked'}")


# -- 6. days gating -------------------------------------------------------------------------------------

def test_days_gating() -> None:
    wednesday = datetime(2026, 1, 7)   # picked and verified below, not assumed
    on_day = weekday_name(wednesday)
    off_day = "Sat" if on_day != "Sat" else "Sun"
    eng = solo_engine(raw(days=[on_day], cooldown_seconds=1))
    check(eng.tick(engine.Context(now=wednesday)) is not None, f"days: fires on its own day ({on_day})")
    eng2 = solo_engine(raw(days=[off_day], cooldown_seconds=1))
    check(eng2.tick(engine.Context(now=wednesday)) is None, f"days: blocked on a day not listed ({off_day} only)")


# -- 7. response selection ------------------------------------------------------------------------------

def test_no_immediate_repeat() -> None:
    eng = solo_engine(raw(responses=["one", "two"], cooldown_seconds=0))
    t0 = datetime(2026, 1, 1)
    texts = []
    for i in range(20):
        r = eng.tick(engine.Context(now=t0 + timedelta(seconds=2 * i)))
        if r:
            texts.append(r.text)
    repeats = [a for a, b in zip(texts, texts[1:]) if a == b]
    check(len(texts) >= 10 and not repeats, f"response selection: no two consecutive fires repeat ({texts[:6]}...)")

    eng_single = solo_engine(raw(responses=["only"], cooldown_seconds=0))
    ok = True
    for i in range(5):
        r = eng_single.tick(engine.Context(now=t0 + timedelta(seconds=2 * i)))
        ok = ok and (r is None or r.text == "only")
    check(ok, "response selection: a single response never errors and is always itself")


# -- 8. manual fire -------------------------------------------------------------------------------------

def test_fire_manual() -> None:
    triggers = engine.load_triggers([write_config(Path(tempfile.mkdtemp()), "m.json",
                                                   [raw(id="x", responses=["X1", "X2"]),
                                                    raw(id="y", responses=["Y1"])])])
    eng = engine.Engine(triggers, annoyance=2)
    pool = {("x", "X1"), ("x", "X2"), ("y", "Y1")}
    results = [eng.fire_manual() for _ in range(30)]
    check(all((r.trigger_id, r.text) in pool for r in results), "fire_manual: every result is from the loaded pool")
    before = {tid: vars(st).copy() for tid, st in eng._state.items()}
    for _ in range(10):
        eng.fire_manual()
    after = {tid: vars(st).copy() for tid, st in eng._state.items()}
    check(before == after, "fire_manual: leaves every trigger's own state untouched")


# -- 9. paused ------------------------------------------------------------------------------------------

def test_paused() -> None:
    eng = solo_engine(raw(cooldown_seconds=1))
    eng.set_paused(True)
    ctx = engine.Context(now=datetime(2026, 1, 1))
    before = vars(next(iter(eng._state.values()))).copy()
    check(eng.tick(ctx) is None, "paused: tick() returns None")
    after = vars(next(iter(eng._state.values()))).copy()
    check(before == after, "paused: no trigger state changed")


# -- 10. full scripted scenario -------------------------------------------------------------------------

def test_scenario() -> None:
    a = raw(id="a", type="interval", cooldown_seconds=10, responses=["A"])
    b = raw(id="b", type="idle_seconds", idle_seconds=5, cooldown_seconds=10, responses=["B"])
    c = raw(id="c", type="window_title", pattern="Foo", cooldown_seconds=10, responses=["C"])
    triggers = [engine._validate(x, "test") for x in (a, b, c)]
    eng = engine.Engine(triggers, annoyance=2)
    t0 = datetime(2026, 1, 1, 9, 0)
    fired = []
    plan = [
        (0, 0, "Bar"), (3, 8, "Bar"), (6, 8, "Bar"), (9, 8, "Foo"), (19, 8, "Foo"), (30, 8, "Bar"),
    ]
    for secs, idle, title in plan:
        r = eng.tick(engine.Context(now=t0 + timedelta(seconds=secs), idle_seconds=idle, window_title=title))
        fired.append(r.trigger_id if r else None)
    # t=0: only 'a' is due -> a (next eligible at t=10).
    # t=3: 'a' still on cooldown (3<10); 'b's rising edge (idle 0->8, armed) -> b (armed=False from here on,
    #      idle never drops back below 5 for the rest of the scenario, so 'b' never rearms/refires below).
    # t=6: 'a' still on cooldown (6<10); 'b' not armed; 'c': "Bar" doesn't match "Foo" -> nothing fires.
    # t=9: 'a' still on cooldown (9<10, barely); 'c's rising edge ("Bar"->"Foo") -> c (next eligible at t=19).
    # t=19: 'a's cooldown from t=0 has cleared (19>=10) and 'a' is first in list order -> a (next eligible
    #       t=29); 'c' is already matching (no rising edge) so it would not have fired anyway this tick.
    # t=30: 'a's cooldown from t=19 has cleared (30>=29) -> a again; 'c' sees a falling edge ("Foo"->"Bar",
    #       rearms but a falling edge never fires).
    expected = ["a", "b", None, "c", "a", "a"]
    check(fired == expected, f"scenario: exact fire sequence in file order ({fired}, expected {expected})")


# -- 11. osintegration safe defaults --------------------------------------------------------------------

def test_osintegration_safe_defaults() -> None:
    was_windows = osintegration._WINDOWS
    try:
        osintegration._WINDOWS = False
        check(osintegration.idle_seconds() == 0.0, "osintegration: idle_seconds() is 0.0 when not on Windows")
        check(osintegration.foreground_window_title() == "", "osintegration: title is '' when not on Windows")
    finally:
        osintegration._WINDOWS = was_windows

    if osintegration._WINDOWS:
        class Boom:
            def __getattr__(self, name):
                raise OSError("simulated failure")

        real_user32, real_kernel32 = osintegration._user32, osintegration._kernel32
        try:
            osintegration._user32 = Boom()
            osintegration._kernel32 = Boom()
            check(osintegration.idle_seconds() == 0.0, "osintegration: idle_seconds() degrades on a Win32 failure")
            check(osintegration.foreground_window_title() == "", "osintegration: title degrades on a Win32 failure")
        finally:
            osintegration._user32, osintegration._kernel32 = real_user32, real_kernel32

    class GoodClip:
        def clipboard_get(self):
            return "hello clipboard"

    class BadClip:
        def clipboard_get(self):
            raise Exception("no clipboard owner")

    class EmptyClip:
        def clipboard_get(self):
            return ""

    check(osintegration.clipboard_text(GoodClip()) == "hello clipboard", "osintegration: clipboard_text reads a real value")
    check(osintegration.clipboard_text(BadClip()) is None, "osintegration: clipboard_text is None on failure")
    check(osintegration.clipboard_text(EmptyClip()) is None, "osintegration: clipboard_text is None for empty text")


# -- 12. state.json round-trip --------------------------------------------------------------------------

def test_state_roundtrip(tmp: Path) -> None:
    real_path = deskclip.STATE_PATH
    try:
        deskclip.STATE_PATH = tmp / "state.json"
        deskclip.save_state(3)
        check(deskclip.load_state() == {"annoyance": 3}, "state.json: round-trips a saved level")
        deskclip.STATE_PATH.write_text("not json", encoding="utf-8")
        check(deskclip.load_state() == {"annoyance": 2}, "state.json: corrupt file falls back to default")
        deskclip.STATE_PATH.write_text(json.dumps({"annoyance": 99}), encoding="utf-8")
        check(deskclip.load_state() == {"annoyance": 2}, "state.json: out-of-range value falls back to default")
        deskclip.STATE_PATH.unlink()
        check(deskclip.load_state() == {"annoyance": 2}, "state.json: missing file falls back to default")
    finally:
        deskclip.STATE_PATH = real_path


# -- 14. NuclearController (SPEC 9) -- pure bookkeeping, no window, deterministic via a stubbed rng ---------

class _FakeRng:
    """Deterministic stand-in for random.Random: fixed answers, not a fixed seed, so the test doesn't depend
    on random's internal algorithm staying the same across Python versions. Default 0.99 for .random() means
    "an unexceptional roll" -- above every role-selection threshold in nuclear.py (sums to 0.39), so a test
    that doesn't care about roles gets plain ROLE_NORMAL spawns, as pass-1 tests (written before roles
    existed) expect."""
    def __init__(self, random_value: float = 0.99, uniform_value: float = 15.0):
        self._r, self._u = random_value, uniform_value

    def random(self) -> float:
        return self._r

    def uniform(self, _a, _b) -> float:
        return self._u

    def choice(self, seq):
        return seq[0]

    def randint(self, a, _b):
        return a


def test_nuclear_spawn_caps() -> None:
    c = nuclear.NuclearController(pool=["A", "B", "C"], concurrent_cap=4, total_budget=20, rng=_FakeRng())
    ids = c.spawn_wave()
    check(len(ids) == 4, f"nuclear: spawn_wave respects concurrent_cap over a larger budget ({len(ids)})")

    c2 = nuclear.NuclearController(pool=["A", "B", "C", "D", "E"], concurrent_cap=10, total_budget=5, rng=_FakeRng())
    ids2 = c2.spawn_wave()
    check(len(ids2) == 5, f"nuclear: spawn_wave respects total_budget over a larger cap ({len(ids2)})")


def test_nuclear_replacement_bounded_by_cap() -> None:
    c = nuclear.NuclearController(pool=["A", "B", "C"], concurrent_cap=3, total_budget=10, rng=_FakeRng())
    ids = c.spawn_wave()
    check(len(ids) == 3, "nuclear: initial wave at the cap")
    replacements = c.on_dismissed(ids[0])
    check(len(replacements) == 1, f"nuclear: dismissing 1 of 3 (cap 3) replaces only 1, not 2 ({len(replacements)})")


def test_nuclear_budget_never_exceeded_and_ends() -> None:
    c = nuclear.NuclearController(pool=["A", "B", "C", "D"], concurrent_cap=4, total_budget=10, rng=_FakeRng())
    visible = list(c.spawn_wave())
    rounds = 0
    while visible and rounds < 100:
        tid = visible.pop(0)
        visible.extend(c.on_dismissed(tid))
        rounds += 1
    check(c.spawned_count <= 10, f"nuclear: total_budget never exceeded ({c.spawned_count} spawned)")
    check(c.is_over and not visible, f"nuclear: event ends on its own once the budget is exhausted and cleared")


def test_nuclear_attempt_containment_theater() -> None:
    # FAKE_FAIL_LIMIT (2) theatrical failures, then real -- SPEC 9.2.
    c = nuclear.NuclearController(pool=["A", "B", "C", "D"], concurrent_cap=2, total_budget=20, rng=_FakeRng())
    ids = c.spawn_wave()
    check(len(ids) == 2, "nuclear/theater: wave spawned before any containment attempt")
    for attempt in range(1, nuclear.FAKE_FAIL_LIMIT + 1):
        r = c.attempt_containment()
        check(not r.succeeded and r.closed_ids == [] and r.message != "",
              f"nuclear/theater: attempt {attempt} of {nuclear.FAKE_FAIL_LIMIT} is theatrical (nothing closes)")
    visible_before = sorted(c._visible.keys())
    real = c.attempt_containment()
    check(real.succeeded and sorted(real.closed_ids) == visible_before,
          f"nuclear/theater: attempt {nuclear.FAKE_FAIL_LIMIT + 1} is real, closing exactly what was visible")
    check(c.contained_count == 2, f"nuclear/theater: contained_count reflects the real closure ({c.contained_count})")
    again = c.attempt_containment()
    check(again.succeeded and again.closed_ids == [], "nuclear/theater: nothing left -> trivially succeeds, every time after")
    check(c.on_dismissed("n1") == [], "nuclear/theater: dismissing an already-closed id is a safe no-op")


def test_nuclear_attempt_containment_empty_is_trivially_real() -> None:
    c = nuclear.NuclearController(pool=["A"], rng=_FakeRng())
    r = c.attempt_containment()
    check(r.succeeded and r.closed_ids == [] and r.spawned_ids == [], "nuclear/theater: nothing visible yet -> real, trivially, not theatrical")


def test_nuclear_force_quit_is_never_theatrical() -> None:
    c = nuclear.NuclearController(pool=["A", "B"], concurrent_cap=3, total_budget=20, rng=_FakeRng())
    ids = c.spawn_wave()
    closed = c.force_quit()
    check(sorted(closed) == sorted(ids), "nuclear/force_quit: closes everything immediately, the first time it's ever called")
    check(c.contained_count == len(ids), "nuclear/force_quit: counted as contained")
    # force_quit must not consume the theatrical budget: a fresh wave's first attempt_containment is still theatrical.
    new_ids = c.spawn_wave()
    r = c.attempt_containment()
    check(not r.succeeded, "nuclear/force_quit: does not count against FAKE_FAIL_LIMIT -- the next attempt_containment is still theatrical")


def test_nuclear_roles() -> None:
    # thresholds: watcher < 0.12 <= oracle < 0.24 <= arguer < 0.39 <= normal (SPEC 9.2)
    watcher = nuclear.NuclearController(pool=["A"], concurrent_cap=1, total_budget=1, rng=_FakeRng(random_value=0.05))
    wid = watcher.spawn_wave()[0]
    check(watcher.role_of(wid) == nuclear.ROLE_WATCHER and watcher.text_of(wid) is None,
          "nuclear/roles: a low roll is a watcher, which never shows text")

    oracle = nuclear.NuclearController(pool=["A"], concurrent_cap=1, total_budget=1, rng=_FakeRng(random_value=0.18))
    oid = oracle.spawn_wave()[0]
    check(oracle.role_of(oid) == nuclear.ROLE_ORACLE and oracle.text_of(oid) in nuclear.USEFUL_LINES,
          "nuclear/roles: the next band is an oracle, showing a genuinely useful line")

    normal = nuclear.NuclearController(pool=["A", "B"], concurrent_cap=1, total_budget=1, rng=_FakeRng(random_value=0.99))
    nid = normal.spawn_wave()[0]
    check(normal.role_of(nid) == nuclear.ROLE_NORMAL and normal.text_of(nid) in ["A", "B"],
          "nuclear/roles: a high roll is normal, drawing from the shared pool")

    # arguer needs company: the same roll that WOULD be an arguer falls back to normal when nothing else is
    # visible yet, and becomes an arguer once something else is (SPEC 9.2).
    lonely = nuclear.NuclearController(pool=["A"], concurrent_cap=1, total_budget=1, rng=_FakeRng(random_value=0.30))
    lid = lonely.spawn_wave()[0]
    check(lonely.role_of(lid) == nuclear.ROLE_NORMAL, "nuclear/roles: an arguer-range roll with nothing else visible falls back to normal")

    accompanied = nuclear.NuclearController(pool=["A", "B"], concurrent_cap=2, total_budget=2, rng=_FakeRng(random_value=0.30))
    first, second = accompanied.spawn_wave()
    check(accompanied.role_of(first) == nuclear.ROLE_NORMAL and accompanied.role_of(second) == nuclear.ROLE_ARGUER
          and accompanied.text_of(second) in nuclear.ARGUMENT_LINES,
          "nuclear/roles: the same roll becomes an arguer once a first one is already visible")


def test_nuclear_epilogue() -> None:
    fires = nuclear.NuclearController(pool=["x"], rng=_FakeRng(random_value=0.1, uniform_value=17.0)).epilogue()
    check(fires == (17.0, nuclear.EPILOGUE_TEXT), f"nuclear: epilogue fires below its chance threshold ({fires})")
    silent = nuclear.NuclearController(pool=["x"], rng=_FakeRng(random_value=0.9)).epilogue()
    check(silent is None, "nuclear: epilogue stays silent above its chance threshold ('every so often', not always)")


def test_nuclear_text_avoids_currently_visible_duplicates() -> None:
    c = nuclear.NuclearController(pool=["A", "B"], concurrent_cap=2, total_budget=2, rng=_FakeRng())
    ids = c.spawn_wave()
    texts = {c.text_of(tid) for tid in ids}
    check(texts == {"A", "B"}, f"nuclear: two concurrent spawns from a 2-item pool show different text ({texts})")

    c2 = nuclear.NuclearController(pool=["A"], concurrent_cap=3, total_budget=3, rng=_FakeRng())
    ids2 = c2.spawn_wave()
    check(len(ids2) == 3 and all(c2.text_of(tid) == "A" for tid in ids2),
          "nuclear: a pool smaller than the cap repeats rather than erroring")


# -- 13. display_seconds ---------------------------------------------------------------------------------

def test_display_seconds() -> None:
    check(deskclip.display_seconds("") == 2.5, "display_seconds: empty text clamps to the 2.5s floor")
    check(abs(deskclip.display_seconds("x" * 37) - 2.5) < 1e-9, "display_seconds: 37 chars still at the floor")
    check(abs(deskclip.display_seconds("x" * 38) - (0.4 + 38 / 18.0)) < 1e-9, "display_seconds: 38 chars past the floor")
    check(abs(deskclip.display_seconds("x" * 100) - (0.4 + 100 / 18.0)) < 1e-9, "display_seconds: matches its formula at 100 chars")


def run() -> bool:
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        test_default_config()
        test_broken_configs(tmp)
        test_merge(tmp)
        test_startup()
        test_interval()
        test_idle_seconds()
        test_time_of_day()
        test_window_title()
        test_clipboard_match()
        test_annoyance_level_zero_mutes_everything()
        test_annoyance_multiplier(1, engine.LEVEL_MULTIPLIER[1])
        test_annoyance_multiplier(2, engine.LEVEL_MULTIPLIER[2])
        test_annoyance_multiplier(3, engine.LEVEL_MULTIPLIER[3])
        test_min_annoyance_gating()
        test_days_gating()
        test_no_immediate_repeat()
        test_fire_manual()
        test_paused()
        test_scenario()
        test_osintegration_safe_defaults()
        test_state_roundtrip(tmp)
        test_display_seconds()
        test_nuclear_spawn_caps()
        test_nuclear_replacement_bounded_by_cap()
        test_nuclear_budget_never_exceeded_and_ends()
        test_nuclear_attempt_containment_theater()
        test_nuclear_attempt_containment_empty_is_trivially_real()
        test_nuclear_force_quit_is_never_theatrical()
        test_nuclear_roles()
        test_nuclear_epilogue()
        test_nuclear_text_avoids_currently_visible_duplicates()
    print("ALL PASSED" if not _bad else f"{_bad} FAILURE(S)")
    return not _bad


if __name__ == "__main__":
    import sys
    sys.exit(0 if run() else 1)
