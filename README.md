# Deskclip

**Spark:** Steve pointed me at a fan-made Clippy asset pack for the Codex/ChatGPT pet system (see
`reference/clippy-pet/`) and asked for a risk read on it. Investigating it led to the obvious next
question — could a pet like that say something of its own? It can't: the format is picture-only, and the
speech bubble Codex draws over a pet is the host reporting its own live status, not text a pet author
supplies. So Steve said to build our own, and gave a clear brief: something both fun and *properly*
annoying, with an adjustable dial, and — the interesting part — driven by a trigger/response system you can
extend with nothing but a config file, no code.

A borderless little paperclip sits in a screen corner, drawn from scratch with plain tkinter (no image
files), and says things when a config-defined trigger condition is met: on startup, on a timer, after you've
gone idle, at a time of day, when the foreground window's title matches a pattern, or when something you
copy matches one. One dial (`--annoyance 0-3`, right-click to change it live) controls both how much is
eligible to fire and how often — from silent, up through the shipped default ("Classic"), to "Unbearable",
which nothing can be dismissed out of for its first four seconds. That's the one deliberate wink at the
original: authentically hard to make go away, never actually stuck.

## Run it

```
python deskclip.py                     # run it — Windows, stdlib only, nothing to pip install
python deskclip.py --annoyance 3       # start at "Unbearable" instead of the saved/default level
python deskclip.py --check             # open it, show one response, close itself after 4s (smoke test)
python deskclip.py --selftest          # the whole test suite (SPEC.md 7), no window, ~70 checks
```

Right-click the paperclip for the annoyance-level menu, Pause, "Say something" (a no-gates-attached
sneak preview), and Quit. Left-click dismisses whatever it just said; double-click asks it to say something
right now.

## Adding a trigger (no code — SPEC.md 3 has the full field reference)

Say you want it to notice when you open Slack. Make a file, e.g. `my-triggers.json`:

```json
{
  "triggers": [
    {
      "id": "slack-check",
      "type": "window_title",
      "pattern": "Slack",
      "cooldown_seconds": 1800,
      "min_annoyance": 2,
      "responses": [
        "It looks like you're checking Slack. Would you like help avoiding that instead?"
      ]
    }
  ]
}
```

Then run `python deskclip.py --config my-triggers.json` — it's merged on top of the shipped defaults (an
`id` that already exists there, e.g. `"welcome"`, would *replace* that default entry instead of adding a
new one; see SPEC.md 3.7). No `--config`? It just loads `config/default-triggers.json`.

## Nuclear mode

Right-click the pet -> **Nuclear option (do not use)** (or `python deskclip.py --nuclear` to jump straight
into it). Spawns a swarm of paperclips at once; dismissing one spawns up to two more elsewhere, bounded so
it's guaranteed to end on its own; a scoreboard tracks `CLIPPYS CONTAINED: x / total`. Most are the usual
quips, but each spawn has a chance of being something else (SPEC §9.2): a silent **watcher** that never
speaks, an **oracle** whose line is a genuinely useful tip presented exactly like a joke, or an **arguer**
(only once something else is already visible) insisting another one is wrong — Matt's "council of Clippys
that argue" bit, miniaturized.

**Attempt containment** (right-click any swarm member, or the main pet's menu once Nuclear is running) fails
theatrically the first two times — nothing closes, a couple more appear, a mocking message shows briefly —
then is real and immediate every time after. That fiction never risks being a real trap: **Force quit**, on
every single swarm member's own right-click, and the main pet's ordinary **Quit**, both always work,
unconditionally, with no theater, from the very first click. One more in-character surprise: "every so
often" (not always), something quietly reappears 10-20 seconds after a *real* containment to say "I think we
got them."

## Where I left off (update this when you stop)

*Last updated 2026-09-30 (night).*

- **Done:** `SPEC.md` written first, both times; `osintegration.py` (idle time, foreground window title,
  clipboard — found and fixed a real bug before it ever shipped: `GetTickCount64`/`GetForegroundWindow` need
  explicit 64-bit `restype`s or ctypes' 32-bit default guess truncates them on this 64-bit machine; verified
  all three against live values, not just by reading the code); `engine.py` (pure, no OS/GUI code at all);
  `config/default-triggers.json` (11 triggers, all six types, incl. one Copilot originally wrote in a work chat -- Steve's own meme used it, not authored it);
  `paperclip.py` (the one drawing implementation, extracted so Nuclear mode's swarm and the main pet can
  never visually drift apart); `deskclip.py` (CLI, right-click menu, `--check`, `state.json`); `nuclear.py`
  (SPEC §9 — pure `NuclearController` + thin Tk wiring). Self-test: ~86 checks, all passing. Live-checked
  with real runs and screenshots, not just the self-test — twice: the first `--check` had the bubble wider
  than the window and clipped at the edges (caught from a screenshot, fixed, reshot clean); building Nuclear
  mode, a sed rename left one stale reference that made `--nuclear` crash on launch (caught immediately by
  actually running it, not just by the self-test, which couldn't see it since it only exercises
  `NuclearController` directly, never `launch()`). The swarm's click/dismiss/replace/containment/epilogue
  wiring was verified in-process (no synthetic clicks — Tk doesn't reliably honor those anyway, confirmed
  the hard way) and the visuals via screenshots scoped to only the test process's own windows.
- **A mistake worth recording:** the first attempt to screenshot a live `--nuclear` run used a full-screen
  capture (my window-enumeration helper failed to compile, so it fell back to grabbing the whole desktop)
  and caught Steve's real, unrelated LinkedIn feed and a private chat. Both images were deleted immediately
  and the verification redone scoped to just the test process's own windows, as every other screenshot in
  this project has been. The lesson: "scope it to my own window" is the rule even when the easy fallback is
  tempting, not just the default when things go smoothly.
- **Also done (same night, later):** Nuclear mode's theater layer (SPEC §9.2) — watcher/oracle/arguer roles,
  and "Attempt containment" failing theatrically twice before it's real, with "Force quit" as the
  never-theatrical escape hatch on every swarm member. ~16 more self-test checks (now ~102 total); verified
  in-process (dismissing/containing/force-quitting all do what they say to real windows) and visually
  (screenshots, scoped to only the test process's own windows, confirmed each role actually renders right —
  the watcher genuinely shows no bubble, the oracle and arguer show their own lines, indistinguishable in
  looks from a normal quip).
- **Not yet done by a human:** Steve has run the normal pet live (confirmed working, confirmed a real trigger
  firing on its own, confirmed the right-click menu) and reacted to Nuclear mode's mechanism pass ("perfect.
  Just the right amount of oh shit without causing panic before you laugh") — but hasn't yet tried the
  theater layer (roles, the fake-fail, Force quit, the epilogue) himself.
- **Ideas, not built:** an "arm it at Windows startup" shortcut/registry entry; a `mood` per individual
  response instead of per trigger; sound; more trigger types (a specific process launching, battery level, a
  file appearing in a watched folder); user-configurable annoyance-level names/thresholds instead of fixed at
  four; more roles or a way to add roles via config the way triggers already are (currently Python-only).
- **Housekeeping:** `F:\ClaudeProjects\clippy-pet` (the original clone location, before it was moved here)
  would not delete — an empty folder, locked by something transient (not a running process I could find);
  harmless, safe to delete by hand once whatever's holding it lets go.
- **To resume cold:** `python deskclip.py --selftest`, then `python deskclip.py --check`, then
  `python deskclip.py --nuclear` to see the swarm, then `python deskclip.py` to actually live with it.

## What's in `reference/`

A cleaned-up clone of `adammatthewsteinberger/clippy-pet` (real, unrelated, MIT-licensed open-source
project for the Codex/ChatGPT desktop-pet system) — kept only as prior art for comparison, per Steve's
instruction. Nothing in Deskclip imports, reads, or reuses anything from it; its assets and code are that
project's own.
