# GestureCraft: context resolver & Fabric mod

The Minecraft side of GestureCraft. It connects to the vision process,
reads the game state every tick, decides what each gesture means right now,
and performs it with the player's own key bindings.

```
gesturecraft-vision run ──TCP 4765──▶ VisionClient ─▶ Resolver ─▶ MinecraftActions ─▶ key bindings / mouse
                                                       ▲    │
                              GameStateReader ─────────┘    └─▶ StatusServer ──TCP 4766──▶ overlay / logger
                      (crosshair target, screen, held item,
                       hunger, water) every tick
```

| folder | what | needs Minecraft? |
|---|---|---|
| `core/src/main/java/gesturecraft/core/` | resolver, rule table, protocol, look/cursor control, sockets | no |
| `core/src/test/java/` | unit tests for all of the above | no |
| `src/main/java/gesturecraft/mc/` | Fabric glue: game state, key presses, HUD, config files | yes |

Pinned to **Minecraft Java 1.21.1**, Fabric Loader 0.16, Java 21
(`gradle.properties`).

## Build and run

Needs a JDK 21 ([Temurin](https://adoptium.net/temurin/releases/?version=21)).
Gradle downloads itself through the wrapper.

```bash
cd mod
./gradlew runClient        # Windows: gradlew runClient
```

The first run downloads Minecraft and Fabric (a few minutes) and opens a
development copy of Minecraft with the mod loaded. No launcher login is
needed for single player.

To use it in your normal Minecraft instead:

```bash
./gradlew build            # -> build/libs/gesturecraft-0.1.0.jar
```

1. Install Fabric Loader for 1.21.1 with the [Fabric installer](https://fabricmc.net/use/installer/).
2. Put `build/libs/gesturecraft-0.1.0.jar` and [Fabric API](https://modrinth.com/mod/fabric-api) (for 1.21.1)
   in `.minecraft/mods/`.
3. Start the "fabric-loader-1.21.1" profile in the launcher.

Every push also builds the jar on GitHub (Actions → CI → artifact
`gesturecraft-mod`).

## In game

- Top left: current context, what each gesture does now, and the last action.
- Bottom right: the look indicator, where the camera hand is compared with
  its resting spot (see `hud.look_indicator` below).
- **F8** pauses / resumes gesture control (releases everything).
- **F9** reloads `rules.json` and `settings.json`.
- Both keys can be rebound in Options → Controls → GestureCraft.
- Keep the Minecraft window focused; Minecraft only breaks blocks while it
  has the mouse. Run the vision side with `--no-preview` or keep its window on
  another screen. The mod turns off "pause on lost focus" so clicking the
  vision window does not open the pause menu.

## Configuration

Written on first start to `.minecraft/config/gesturecraft/`
(or `mod/run/config/gesturecraft/` with `runClient`):

- `rules.json`: what each gesture does in each context, hold / repeat /
  toggle modes and repeat speed, confirm holds, the stop-palm lock. See [docs/RULES.md](docs/RULES.md).
- `settings.json`: vision host/port, look speed, dead zone, curve, smoothing,
  snap-turn mode, cursor speed, HUD on/off, watchdog.

`settings.json` → `look`:

| key | default | |
|---|---|---|
| `mode` | `smooth` | `snap` turns `snap_angle` degrees per flick, for unsteady hands |
| `dead_zone` | 0.06 | offsets below this are ignored |
| `full_speed_at` | 0.40 | offset that gives full speed |
| `curve` | 1.4 | 1 = linear, higher = finer control near the centre |
| `yaw_speed`, `pitch_speed` | 200, 140 | degrees per second at full speed |
| `invert_y` | false | |
| `filter` | `one_euro` | how the hand position is smoothed: `one_euro` (steady when still, little lag when moving), `exponential` (fixed `smoothing_ms` lag) or `none` |
| `min_cutoff_hz` | 1.0 | One Euro: smoothing while the hand is still; lower = steadier, laggier |
| `beta` | 4.0 | One Euro: how fast smoothing drops away when the hand moves; higher = snappier, twitchier |
| `smoothing_ms` | 60 | only with `filter: "exponential"` |
| `instant_stop` | true | stop turning as soon as the hand is back in the dead zone |
| `freeze_gestures` | fist, point | camera-hand gestures that pause looking |

Looking around reads the newest camera frame on every rendered frame instead
of waiting for the next game tick (20 per second), which takes up to 50 ms
of lag out. An untouched `look` section from an older version is replaced
with these defaults on start; an edited one is left alone.

`settings.json` → `hud.look_indicator` (default true): a small box in the
bottom right while playing. Its centre is the camera hand's resting spot,
the inner square the dead zone, the edge full speed. The dot is your camera
hand: white = at rest, green = turning, orange = looking frozen by a
camera-hand fist or point.

## Safety rules

- A gesture's meaning is fixed when it starts; held actions keep going until
  the gesture ends. Repeat actions (attack, place) only fire again while the
  latest camera frame still shows the gesture, and stop if the crosshair moves
  onto a villager, player or pet that would need a confirm hold.
- Context must be stable for 150 ms before gestures follow it.
- Attacking villagers, players, pets and player-built golems needs an 800 ms
  confirm hold, as does `drop_item`.
- Opening a screen, pausing, reloading rules, the vision process closing, or
  no vision frames for 1 s releases every key and toggle.
- Input goes through Minecraft's own key bindings, never OS-level key
  injection, so nothing can leak into another window.

## Testing without Minecraft or a webcam

```bash
./gradlew -p core test                          # resolver unit tests, no Minecraft download
./gradlew test                                  # same tests inside the mod build

# pretend vision + pretend game state:
gesturecraft-vision simulate                    # terminal 1: type fist, point, palm, rest, swipe left, look 0.3 0, cam fist...
./gradlew -p core run --args="--state block"    # terminal 2: prints what the mod would press
```

Dry-run states: `none`, `block`, `mob`, `villager`, `food`, `water`,
`inventory`, `menu`. `--rules path/to/rules.json` tests an edited rule file.
The dry run also publishes the status stream on port 4766 like the mod
(`--status-port 0` to turn it off), so `gesturecraft-vision testmode` can
measure gesture-to-resolver latency without Minecraft.
`gesturecraft-vision simulate` also works with the real game (`runClient`).

## For the overlay / settings UI

The mod publishes the current context, mapping, active actions and every
action with its latency on TCP 4766: [docs/STATUS.md](docs/STATUS.md). The
settings UI can edit `rules.json` / `settings.json` and ask the player to
press F9.

## Known limits

- Not run in a real Minecraft session from the cloud environment this was
  written in; the mod is compiled by CI and the resolver is unit tested.
  First real playtest may need tuning of look speed and dead zone.
- Inventory shift-click and virtual mouse use two small mixins; if a future
  Minecraft version breaks them the mod logs a warning and falls back.
- Walking by leaning is not available until the vision module tracks body pose.
