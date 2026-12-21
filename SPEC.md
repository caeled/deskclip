# Deskclip — SPEC

A desktop companion in the spirit of the old Microsoft Office Assistant: pops up in a corner, watches a few
harmless signals about what you're doing, and says something — sometimes useful, sometimes not, always
uninvited. Built from scratch (no borrowed art, no borrowed code); `reference/clippy-pet/` is a cleaned-up
clone of a real, unrelated open-source project (a Codex/ChatGPT desktop-pet asset pack) kept only as prior
art for comparison — nothing in Deskclip depends on it or reuses its files.

The one design goal that matters most: **what it says, and when, is entirely config-driven.** The program
ships a handful of default triggers to be useful and funny out of the box; adding, changing or removing a
trigger never requires touching Python — only a JSON file.

Windows only (it uses two small Win32 calls for idle time and the foreground window title; see §4). Pure
Python 3, standard library only — no `pip install` needed.

## 1. Pieces

```
osintegration.py    Reads the live OS state a trigger can react to (§4). The only code that touches
                     Windows APIs or the real clipboard; everything below takes its output as plain data.
engine.py            Pure, deterministic trigger engine (§2, §3): loads and validates config, decides what
                     fires on a given tick given a Context, holds no OS or GUI code, fully unit-testable.
deskclip.py          Entry point: CLI (§6), the tkinter window (§5), wires engine + osintegration together.
                     Importing it (selftest.py does) never opens a window -- only running it does.
selftest.py           Everything in §7. Imports deskclip/engine/osintegration; opens no window itself either.
config/default-triggers.json   The shipped default trigger set (§3.4).
state.json           Written next to deskclip.py to remember the chosen annoyance level between runs (§6).
                     Missing or unreadable -> silently use the default; never a fatal error.
```

## 2. The engine's contract

```
Context(now: datetime, idle_seconds: float, window_title: str, clipboard_text: str | None)
```
One `Context` is built fresh each tick (§4) and is the *only* input the engine ever sees about the outside
world — this is what makes every rule in §3 testable with a plain Python object and no window, no real
clock, no real clipboard.

```
Engine(triggers: list[Trigger], annoyance: int = 2, paused: bool = False)
  .tick(ctx: Context) -> FireResult | None      # advances all trigger state by one tick; fires at most one
  .fire_manual() -> FireResult                  # ignores every gate; ad-hoc "say something" (§3.6)
  .set_annoyance(level: int) -> None            # 0-3, see §3.3
  .set_paused(paused: bool) -> None             # while paused, tick() always returns None and touches
                                                 # no trigger state at all (no cooldowns tick down either)
FireResult(trigger_id: str, text: str, mood: str)
```
`tick()` evaluates the loaded triggers **in file order** and fires the first one whose gates (§3.1-§3.2) and
type condition (§3.5) all hold; it updates that trigger's own state (§3.5) and returns immediately. At most
one `FireResult` per tick — there is no queueing; a trigger that just missed out because another trigger
fired first is reconsidered on the next tick like any other.

## 3. Triggers

### 3.1 Fields (every trigger, regardless of type)

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Unique string. Loading two triggers with the same `id` **from the same file** is a config error; the same `id` appearing in a **later** file (§3.7) is a deliberate override, not an error. |
| `type` | yes | One of the six in §3.5. |
| `responses` | yes | List of ≥ 1 non-empty strings. One is chosen at random each fire; if the list has more than one entry, the one just shown is never chosen again immediately next time (no other memory — the third fire can repeat the first). |
| `mood` | no (default `"idle"`) | `"idle"` or `"wave"` — which little animation plays while the response is on screen (§5.2). Unknown value is a config error. |
| `min_annoyance` | no (default `0`) | Integer 0-3. The trigger is only ever eligible when the current annoyance level (§3.3) is `>=` this. |
| `cooldown_seconds` | no (default `60`) | Minimum real seconds between two fires of this trigger, **before** the annoyance-level multiplier (§3.3) is applied. Also doubles as the entire firing condition for `type: interval` (§3.5). |
| `jitter_seconds` | no (default `0`) | After firing, the next cooldown is `cooldown_seconds * multiplier + uniform(-jitter, +jitter)` (floored at 1 second) instead of the exact value, so an `interval` trigger doesn't feel metronomic. |
| `days` | no (default: every day) | List of `Mon Tue Wed Thu Fri Sat Sun`. The trigger is only eligible on these weekdays (by `Context.now`). |

### 3.2 Universal gates, checked in this order

A trigger is *eligible* this tick only if, in order: paused is false; `min_annoyance <= annoyance`;
today's weekday is in `days` (or `days` is absent); and its cooldown (§3.3) has elapsed. Only then is its
type condition (§3.5) checked.

### 3.3 Annoyance levels

One integer, 0-3, set at startup and changeable live from the tray menu (§5.3); persisted in `state.json`.

| Level | Name | Eligible triggers | Cooldown multiplier | Extra rule |
|---|---|---|---|---|
| 0 | Muted | none (nothing ever fires) | — | — |
| 1 | Occasional | `min_annoyance <= 1` | x3 (rarer than authored) | — |
| 2 | Classic (default) | `min_annoyance <= 2` | x1 (authored value exactly) | — |
| 3 | Unbearable | `min_annoyance <= 3` (everything) | x0.34 (~3x more often) | A bubble shown at level 3 cannot be dismissed for its first 4 seconds on screen (§5.2). Changing away from level 3 lifts the floor on whatever is already showing immediately. |

### 3.4 The shipped defaults (`config/default-triggers.json`)

Ship at least one trigger of each of the six types in §3.5, all genuinely usable, none a placeholder. Exact
wording is free (the point is variety and a bit of personality); the file itself is the spec for the rest —
`engine.py`'s config loader (§3.7) is what every entry must satisfy.

### 3.5 Trigger types and their one extra condition

Each type keeps its own small piece of state per trigger (kept in the `Engine`, not in `Context`, so it
survives across ticks; reset only by process restart).

| `type` | Extra field(s) | Fires when | Own state |
|---|---|---|---|
| `startup` | none | Exactly once: the first tick this trigger is ever evaluated, regardless of cooldown. | `fired: bool` |
| `interval` | none (uses `cooldown_seconds`/`jitter_seconds` directly, §3.1) | Its cooldown has elapsed (or it has never fired). This is the *only* condition — `interval` adds nothing beyond §3.2. | none beyond the universal cooldown timestamp |
| `idle_seconds` | `idle_seconds: number` (required) | Rising edge only: `Context.idle_seconds >= idle_seconds` **and** the user was seen active (idle below the threshold) at some tick since this trigger last fired. Staying idle past the threshold fires it once, not every tick. | `armed: bool` |
| `time_of_day` | `time: "HH:MM"` (required, 24h) | `Context.now` has reached or passed `time` today **and** it has not already fired on this calendar date. | `last_fired_date: date \| None` |
| `window_title` | `pattern` (required, regex, case-insensitive) | Rising edge only: `pattern` matches `Context.window_title` now and did not match on the previous tick. Switching to a different window and back re-arms it. | `was_matching: bool` |
| `clipboard_match` | `pattern` (required, regex, case-insensitive) | `pattern` matches `Context.clipboard_text` **and** the clipboard's text has changed since the last tick (so leaving the same matching text on the clipboard fires once, not on every poll). Clipboard text is matched in memory only for this one check and is never written to a file, logged, or sent anywhere. | `last_clipboard_text: str \| None` |

A malformed `pattern` (does not compile) or a `time_of_day` whose `time` does not parse as `HH:MM` is a
config error at load time (§3.7), not a runtime one.

### 3.6 Manual fire

`fire_manual()` picks uniformly from every loaded trigger's `responses` (flattened, ignoring `min_annoyance`,
`days`, cooldowns and even `paused`) and returns it as a `FireResult` whose `trigger_id` is the trigger it
came from. It never reads or writes any trigger's cooldown/edge state — asking to "say something now" must
never disturb that trigger's regular schedule. Reachable from the right-click menu (§5.3) and by
double-clicking the character.

### 3.7 Loading and merging config

`load_triggers(paths: list[Path]) -> list[Trigger]` reads each file in order (default file first, then
`--config` files in the order given, §6); each file is a JSON object `{"triggers": [ {...}, ... ]}`. Within
one file, a repeated `id` is a config error. Across files, a later file's trigger with the same `id`
**replaces** the earlier one entirely (not merged field-by-field) and keeps its position from the *first*
file it appeared in, so file order in the merged list — and therefore evaluation order (§2) — stays
predictable. Every trigger is validated (§3.1, §3.5) as it is merged in; the first invalid trigger anywhere
aborts loading with a message naming the file, the trigger's `id` (or its index if `id` itself is missing/
duplicated), and the specific problem.

## 4. `osintegration.py`: the only code that touches the OS

Three read-only calls, one per line of `Context` (`now` is just `datetime.now()`):

- `idle_seconds() -> float` — seconds since the last keyboard or mouse input, system-wide, via
  `user32.GetLastInputInfo` compared against `kernel32.GetTickCount64`.
- `foreground_window_title() -> str` — the title of the current foreground window, via
  `user32.GetForegroundWindow` + `user32.GetWindowTextW`; `""` if there is none or it fails.
- `clipboard_text() -> str | None` — the clipboard's text via Tk's own `clipboard_get()` (the window already
  has a Tk root); `None` if the clipboard has no text or reading it raises.

Every one of these **catches its own failures and returns the safe default above** — `idle_seconds`,
`foreground_window_title` and `clipboard_text` must never raise, because a tick must never crash the
program over a transient OS hiccup. Not meaningful off Windows; the two ctypes calls are behind a
`sys.platform == "win32"` check and fall back to `0.0` / `""` elsewhere so the engine and its tests still run
anywhere, even though the packaged program is Windows-only in practice.

## 5. The window

### 5.1 Shape and placement

Borderless (`overrideredirect`), always-on-top, no taskbar entry, sized to fit the character plus an
expanded speech bubble. Positioned in one screen corner (`--corner`, §6; default bottom-right) with a fixed
margin from the screen edge. Fully click-through is not attempted — clicking the character or bubble is how
you dismiss it (§5.2) and reach the menu (§5.3).

### 5.2 The character and the bubble

An original bent-wire paperclip, drawn with plain `tkinter.Canvas` primitives (arcs and lines) — no image
files, no Pillow. Two small dark dots for eyes, a short arc for a mouth. Two moods:
- `idle`: a slow one-pixel vertical bob, eyes open, mouth flat.
- `wave`: like idle, plus one loop of a short line "arm" swinging out and back once at the start.

While a `FireResult` is on screen: the mouth animates open/closed a few times per second ("talking") and the
bubble shows its `text`, word-wrapped. Display duration is `max(2.5, 0.4 + len(text) / 18)` seconds (a crude
reading-speed estimate), except that at annoyance level 3 the bubble additionally cannot be dismissed by a
click before 4 seconds have elapsed (§3.3) — the duration timer and the click-to-dismiss floor are
independent; whichever ends later actually closes it. Only one bubble at a time; a new `FireResult` arriving
while one is showing replaces it immediately (the new one's own duration/floor rules apply from that
moment).

### 5.3 Interaction

- **Left-click** the character or bubble: dismiss now (subject to the level-3 floor above).
- **Double-click** the character: `fire_manual()` and show its result immediately (replacing whatever is
  showing).
- **Right-click** the character: a context menu —
  `Annoyance level` submenu with the four names from §3.3 as radio choices (changing it calls
  `set_annoyance` and rewrites `state.json`); `Pause`/`Resume` (calls `set_paused`; independent of the
  annoyance level — pausing does not change the stored level, and un-pausing restores it exactly); `Say
  something` (same as double-click); `Quit`.

## 6. CLI (`deskclip.py`)

```
deskclip.py                          run normally: load config, restore annoyance from state.json (else 2),
                                      open the window, tick forever on a timer until Quit
  --annoyance {0,1,2,3}               override the saved/default level for this run (still saved on change
                                      from the menu)
  --config PATH                      an extra trigger file merged on top of the defaults (repeatable, §3.7)
  --no-default-config                 skip config/default-triggers.json; only --config files are loaded
  --corner {br,bl,tr,tl}               default br
  --poll-seconds FLOAT                 tick interval, default 2.0
  --check                              open the window, fire the startup trigger (or fire_manual() if none
                                      is loaded), keep it open 4 seconds with the animation running, then
                                      exit 0 on its own — a smoke test that needs no clicking
  --selftest                           run every check in §7, print PASS/FAIL per check, exit 0 only if all
                                      passed; opens no window
```

## 7. Self-test

No window, no real clock, no real OS calls, no real clipboard — every check builds `Context` values and an
`Engine` directly and drives `tick()` by hand, per the project's "never script clicks on a live desktop"
rule. At minimum:

- the shipped `config/default-triggers.json` loads clean and contains all six types (§3.4);
- one deliberately-broken config per failure mode in §3.1/§3.5/§3.7 is rejected, each with a message naming
  the right file/id/problem;
- merging a second file that overrides one `id` and adds a new one produces exactly that (§3.7);
- each of the six types in §3.5 fires exactly when its table row says and not otherwise, including the
  edge-triggered ones' rearm behaviour and `time_of_day`'s once-per-date rule;
- the annoyance table (§3.3) is exact: level 0 fires nothing; the same elapsed time fires/doesn't fire a
  fixed trigger at levels 1/2/3 exactly as the multiplier predicts; `min_annoyance` gating is respected at
  every level;
- `days` gating restricts to the given weekdays and no others;
- response selection never repeats the immediately-previous text when ≥ 2 responses exist;
- `fire_manual()` returns a response from the loaded pool and leaves every trigger's own state untouched;
- `paused` makes `tick()` return `None` and confirms no trigger state changed underneath it;
- a full scripted multi-tick scenario mixing several types asserts the exact ordered sequence of trigger ids
  that fire;
- `osintegration.py`'s three functions degrade to their documented safe defaults if the underlying call
  fails (simulate the failure; do not require being on Windows to run the self-test);
- `state.json` round-trips the annoyance level and a missing/corrupt file falls back to the default without
  raising.

## 8. What this deliberately doesn't do

No sound, no network access, no telemetry, no data leaves the process ever. No attempt at being unclosable —
annoying on purpose within the rules above, never actually stuck. Not cross-platform (§4) and not trying to
be. No borrowed Clippy art or text; `reference/clippy-pet/` is comparison material only, per Steve's
instruction, and nothing here imports or reads from it.
## 9. Nuclear mode

A deliberate escalation past "Unbearable", reached from the main pet's right-click menu ("Nuclear option (do
not use)" -- the warning label is the whole bit) or
`--nuclear` on the CLI (which launches straight into it, skipping the single pet). Purely a UI/orchestration
layer on top of everything above: `engine.py` is untouched, and it draws no content of its own for the
*normal* role (§9.2) -- that text pool is exactly the same flattened `(trigger, response)` pool
`fire_manual()` draws from (§3.6). Built in two passes, both shipped: §9.1 is the mechanism (spawn/dismiss/
contain/budget), §9.2 is the theater on top of it (roles, and "Attempt containment" with personality).

### 9.1 The mechanism

```
NuclearController(pool: list[str], concurrent_cap: int = 6, total_budget: int = 15)
  .spawn_wave() -> list[str]            new ids to spawn now, capped by concurrent_cap and remaining budget
  .on_dismissed(id: str) -> list[str]   marks one contained; returns 0-2 new ids to spawn as replacements
  .attempt_containment() -> AttemptResult   see §9.2 -- may be theatrical before it is real
  .force_quit() -> list[str]            every currently-visible id, with no replacements, no theater, ever:
                                         the unconditional escape hatch (see "always a real way out" below)
  .is_over -> bool                      true once total_budget has been spawned and none remain visible
  .contained_count, .total_budget
```

**Spawn rule:** dismissing one spawns up to 2 replacements, bounded so the number visible at once never
exceeds `concurrent_cap` and the total ever spawned never exceeds `total_budget` -- the event is therefore
guaranteed to end on its own even if nothing is ever dismissed on purpose. Text for a new spawn is chosen at
random from the pool its role (§9.2) draws from, avoiding whatever text any other currently-visible one is
already showing when that pool is large enough to allow it.

**Window:** each spawned instance is a small window at a random corner, a random point along a screen edge,
or (occasionally) dead centre, drawn with the same character+bubble look as the main pet (factored into
`paperclip.py` so there is exactly one drawing implementation). A small scoreboard window shows `CLIPPYS
CONTAINED: x / total`, updates on every dismissal, and closes shortly after the event ends.

**Always a real way out, nuclear or not (§8):** every swarm window's right-click offers two things --
"Attempt containment" (§9.2: themed, may theatrically claim to fail at first) and "Force quit" (calls
`force_quit()`: immediate, unconditional, no theater, every time). The main pet's own "Quit" (present on its
menu regardless of Nuclear mode) destroys the whole Tk root and so, as an ordinary consequence of how Tk
tears down a window tree, every swarm window and the scoreboard along with it -- a second, always-available,
completely undecorated exit. §8's "never actually stuck" promise is never spent on the joke in §9.2.

### 9.2 The theater

**Roles.** Each spawn is assigned a role once, at spawn time, by one weighted roll: `watcher` (12%), `oracle`
(12%), `arguer` (15%, and only ever rolled when at least one other instance will be visible alongside it --
otherwise it falls back to `normal`), else `normal` (the rest, ~61%). A role's text comes from its own pool,
picked and de-duplicated against other currently-visible text exactly as in §9.1:

| Role | Pool | Looks like |
|---|---|---|
| `normal` | the shared trigger-response pool (§9.1) | any other response from the config |
| `watcher` | (none) | never shows a bubble at all, and its mouth never "talks" -- just the idle bob, present and silent |
| `oracle` | a small fixed list of genuinely useful one-liners (a real keyboard shortcut, a real tip) | presented identically to `normal` -- same bubble, same mood, indistinguishable at a glance, which is the joke |
| `arguer` | a small fixed list of lines insisting another visible one is wrong (e.g. "That one's wrong, by the way.") | presented identically to `normal` too |

**"Attempt containment" with personality.** `NuclearController` counts how many times `attempt_containment()`
has been called this event. The first `FAKE_FAIL_LIMIT` (2) calls are theatrical: nothing is actually closed;
instead up to 2 more are spawned (bounded exactly as a normal dismissal would be, §9.1) and a mocking message
is returned instead of succeeding, always opening with "It looks like you're trying to quit." (GPT's line,
via Steve -- the single most Clippy-coded way to say it). The call after that -- and every one after -- is the real thing: every
visible id closes, for good. `AttemptResult(succeeded: bool, closed_ids: list[str], spawned_ids: list[str],
message: str)` carries whichever happened. Calling `force_quit()` is never theatrical, at any point, and
does not count against `FAKE_FAIL_LIMIT` -- it is the deliberate asymmetry from "fiction of being trapped"
(the theater, bounded to 2 fake failures and only on the specifically-themed button) and "actually trapping
the user" (impossible: `force_quit()` and the main pet's "Quit" both always, immediately work).

**The epilogue (unchanged from pass 1, SPEC 9.1):** fires only after a *real* end -- a real
`attempt_containment()`, a `force_quit()`, or the budget running out on its own -- never after a theatrical
failure, since the event has not actually ended yet when one of those happens.

