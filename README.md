# GestureCraft

Adaptive, camera-based gesture control that makes Minecraft playable for
people with limited hand mobility. AME434 course project.

A webcam and a few minutes of calibration replace keyboard and mouse. The
same gesture does different things depending on what is happening in the
game: a closed fist mines when you look at a block, attacks a mob, eats when
you are hungry and holding food, and picks up items in the inventory.

```
 webcam ─▶ vision/ (Python)                          mod/ (Java, Fabric)
           MediaPipe hands → k-NN on your own        context resolver: gesture + game state → action
           gesture samples → debounce/swipes   ───▶  rule table (rules.json), safety rules, look control
           TCP 127.0.0.1:4765, JSON lines            presses Minecraft's own key bindings
                                                     status stream on TCP 4766 → overlay
```

| Part | Folder | Owner |
|---|---|---|
| Vision & ML: MediaPipe hand tracking, k-NN gesture classifier, accuracy testing | [`vision/`](vision/) | Jerry Chen |
| Game & context engine: Fabric mod, context resolver & rule table | [`mod/`](mod/) | Alex Holstein |
| UX & evaluation: overlay & settings UI, testing and analysis | _to be added_ (reads [`mod/docs/STATUS.md`](mod/docs/STATUS.md)) | Mikel |

Everything runs on the CPU of an ordinary laptop; the GPU stays free for
Minecraft.

---

## Setup

You need:

- **Python 3.9–3.12** (3.11 recommended; MediaPipe has no wheels for newer
  versions yet). Anaconda is fine.
- **JDK 21** for the mod, e.g. [Eclipse Temurin 21](https://adoptium.net/temurin/releases/?version=21).
  Check with `java -version`.
- A webcam.
- To play in your normal game: **Minecraft Java Edition** (1.21.1). For
  development, `./gradlew runClient` starts a test copy without logging in.

### 1. Get the code

```bash
git clone https://github.com/ShadowLeafa/AME434_Project.git
cd AME434_Project
```

### 2. Vision (Python)

```bash
cd vision
python -m venv .venv
.venv\Scripts\activate             # Windows
# source .venv/bin/activate        # macOS / Linux
pip install -e ".[test]"
```

With Anaconda: `conda create -n gesturecraft python=3.11`, `conda activate
gesturecraft`, then the `pip install` line.

The hand-tracking model (~8 MB) downloads on first use. On headless Linux,
install `libegl1` and `libgles2`.

### 3. Calibrate (about 2 minutes, once per person)

```bash
gesturecraft-vision check          # camera + lighting check; also shows which hand is L / R
gesturecraft-vision calibrate      # record fist, point, open_palm, neutral, your own way
```

`check` draws **L** and **R** on your hands. If they are the wrong way
round, add `--swap-hands` to every command. By default your **left hand
looks around** (move it from its resting spot like a joystick) and your
**right hand makes gestures**. Use `--camera-hand right` to swap roles, or
`--max-hands 1` for one-hand mode. More in [vision/README.md](vision/README.md).

### 4. Build and start the mod

In a second terminal:

```bash
cd mod
gradlew runClient                  # Windows
# ./gradlew runClient              # macOS / Linux
```

The first build downloads Gradle, Minecraft and Fabric, which takes a few
minutes. A Minecraft window opens with GestureCraft loaded. Create a world
(Creative is easiest for a first try).

To install into your normal Minecraft instead, run `gradlew build` and follow
[mod/README.md](mod/README.md#build-and-run) (Fabric Loader + Fabric API +
`build/libs/gesturecraft-0.1.0.jar` in `.minecraft/mods`).

### 5. Play

Start the vision stream (either order works; the mod reconnects by itself):

```bash
cd vision
gesturecraft-vision run --no-preview      # or leave the preview on, on a second monitor
```

To keep the preview on the same screen as the game, shrink it into a corner (remembered for next time; + / - or dragging its edge also resizes it):

```bash
python -m gesturecraft_vision run --preview-scale 0.5 --preview-corner top-right
```

In Minecraft, the top-left HUD shows the current context and what each
gesture does right now, e.g.

```
GestureCraft: Looking at block
fist: mine (hold)   point: place (repeat)   palm: jump   swipe right: hotbar next   swipe left: hotbar prev
camera hand  fist: walk forward (toggle)   point: open inventory
```

`(hold)` keeps going while you hold the gesture, `(repeat)` fires again and
again while you hold it (keep pointing to keep placing blocks, keep a fist on
a mob to keep attacking), `(toggle)` turns on with one gesture and off with
the next. A quick gesture still does it once.

| | default |
|---|---|
| look around | move the camera (left) hand away from its resting spot |
| walk | camera-hand fist toggles walking forward (until lean-to-walk exists) |
| open inventory | camera-hand point |
| mine / attack / eat / pick up | right-hand fist (depends on context); hold it to keep attacking |
| place | right-hand point; hold it to keep placing |
| jump / shield / close inventory / swim up | right-hand open palm |
| change hotbar slot | thumb swipe left / right |
| lock the current meaning | hold the open palm 1 s (again to unlock); not while swimming up or shielding |
| pause everything | **F8** |
| reload edited rules | **F9** |

Keep the Minecraft window focused while playing. Gestures, contexts, toggles
and safety holds are all editable: [mod/docs/RULES.md](mod/docs/RULES.md).

---

## Testing without a webcam or without Minecraft

```bash
# fake gestures from the keyboard instead of the camera
gesturecraft-vision simulate
#   > fist          > rest          > swipe right
#   > look 0.3 0    > cam fist      > hold palm 1.2      > quit

# the resolver alone, with a pretend game state (no Minecraft download)
cd mod
gradlew -p core run --args="--state block"     # states: none block mob villager food water inventory menu

# unit tests
cd vision && pytest
cd mod && gradlew -p core test                 # or `gradlew build` for the full mod build + tests
```

`simulate` works with the real game too: run it instead of `gesturecraft-vision run`.

## Measuring accuracy and latency (testing mode)

With Minecraft running and the player looking at a block, run this instead
of `gesturecraft-vision run`:

```bash
gesturecraft-vision testmode
```

It prompts each gesture 5 times, then asks for 60 s without gestures, and
fills in the evaluation table: gesture accuracy (target ≥ 70 %), input
latency from gesture to key press in the game (≤ 300 ms) and false
activations per minute (≤ 5). Results go to
`~/.gesturecraft/<profile>/reports/` as Markdown, CSV and JSON. Details in
[vision/README.md](vision/README.md#testing-mode-fills-in-the-evaluation-table).

## Troubleshooting

| problem | fix |
|---|---|
| HUD says `[no vision]` | start `gesturecraft-vision run`; check nothing else uses port 4765 |
| gestures recognized (`listen --events` shows them) but nothing happens | Minecraft window must be focused; check the HUD is not `[paused, F8]`; the gesture may be `none` in this context (HUD line 2) |
| view drifts | the camera hand is off its resting spot: move it back into the outline in the vision preview (or the centre of the bottom-right box in game). To move the resting spot, press C in the preview with your hands where they rest. Or raise `look.dead_zone` in `mod/run/config/gesturecraft/settings.json`, then F9 |
| view too fast / slow | `look.yaw_speed`, `look.pitch_speed`; or `look.mode: "snap"` |
| view too jittery / too laggy | `look.beta` (lower = calmer, higher = snappier), `look.min_cutoff_hz` (lower = steadier when holding a turn) |
| left / right hands swapped | `--swap-hands` on the vision commands |
| `gradlew` says Java version is wrong | install JDK 21 and point `JAVA_HOME` at it |
| camera hangs on Windows | see [vision/README.md](vision/README.md); DirectShow is tried first |
| a rule does not apply | F9 shows the number of warnings; details are in `logs/latest.log` |

## Repository layout

```
vision/                 Python: hand tracking, classifier, calibration, accuracy tests, simulator
  docs/INTERFACE.md     gesture stream protocol (vision → mod)
mod/                    Fabric mod (Gradle)
  core/                 resolver, rules, protocol: plain Java, testable without Minecraft
  src/                  Minecraft glue
  docs/RULES.md         rule table reference
  docs/STATUS.md        status stream (mod → overlay)
.github/workflows/      CI: builds the mod jar, runs both test suites
```
