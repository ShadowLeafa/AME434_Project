# Gesture stream interface (vision → game)

**Protocol v2** (two hands). Changes from v1 are listed at the end.

This is the contract between the vision & ML module (this folder) and the
context resolver / Fabric mod side. The vision process recognizes gestures and
streams them; it knows nothing about Minecraft. Deciding what a gesture *does*
(mine vs. attack, confirm holds, the "stop" palm lock, dead zones) belongs to
the resolver.

## Transport

- TCP, **127.0.0.1:4765** (change with `gesturecraft-vision run --port`).
- The vision process is the **server**; the resolver connects as a client.
  Any number of clients may connect (e.g. resolver + overlay + a logger).
- **Newline-delimited JSON** (UTF-8): one JSON object per line.
- Server → client only. Clients never need to send anything.
- A client that stops reading is disconnected so it can never slow down
  recognition. Reconnect if the socket closes. Ignore any line that fails to
  parse (only possible as the last line before a disconnect).
- Unknown message types and unknown fields must be ignored, so we can add
  fields without breaking the mod. Breaking changes bump `v`.

## Messages

Every message has a `type`.

### `hello` (once, on connect)

```json
{"type":"hello","v":2,"profile":"default","gestures":["fist","neutral","open_palm","point"],"non_action":["none","neutral"],"swipe":true,
 "roles":{"left":"camera","right":"gestures"},"max_hands":2}
```

| field | meaning |
|---|---|
| `v` | protocol version (currently 2) |
| `profile` | which user's calibration is loaded |
| `gestures` | every label the classifier can output (from calibration; user-defined, so do not hard-code) |
| `non_action` | labels that should never trigger an action |
| `swipe` | whether `swipe` events will be sent |
| `roles` | what each of the user's hands is for: `camera` (looking around) or `gestures`. Default left = camera, right = gestures. Both are `gestures` in one-hand mode or with `--camera-hand none` |
| `max_hands` | 1 or 2 |

### `frame` (every processed camera frame, ~30 Hz)

```json
{"type":"frame","seq":1042,"t":1763879000.1234,
 "gesture":"fist","held_ms":640.0,"raw":"fist","confidence":0.94,
 "hand":{"side":"right","handedness":"Right","palm":[0.68,0.47],"offset":[0.04,-0.06]},
 "hands":{
   "left": {"role":"camera","gesture":"open_palm","held_ms":5210.0,"raw":"open_palm","confidence":1.0,"palm":[0.31,0.52],"offset":[-0.12,0.03]},
   "right":{"role":"gestures","gesture":"fist","held_ms":640.0,"raw":"fist","confidence":0.94,"palm":[0.68,0.47],"offset":[0.04,-0.06]}
 },
 "look":[-0.12,0.03],
 "latency_ms":14.2}
```

| field | meaning |
|---|---|
| `seq` | frame counter, increases by 1 |
| `t` | capture time, Unix seconds |
| `hands.left`, `hands.right` | the user's real left and right hand, or `null` when that hand is not visible. Each hand is classified and debounced on its own |
| `hands.*.role` | `camera` or `gestures` (from `hello.roles`) |
| `hands.*.gesture` | **debounced** gesture of that hand. `none` when the pose is not a trained gesture |
| `hands.*.held_ms` | how long that hand has held its gesture. Use for confirm holds and the 1 s "stop palm" lock |
| `hands.*.raw`, `confidence` | this frame's classifier output before debouncing, and its k-NN vote share 0..1 |
| `hands.*.palm` | palm centre in image coordinates, 0..1, origin top-left, image already mirrored (x grows to the user's right) |
| `hands.*.offset` | palm position relative to that hand's calibrated resting position, roughly −1..1 per axis. +x = right, +y = down |
| `look` | shortcut: `offset` of the `camera` hand, or `null` when it is not visible (or no hand has the camera role). Drive look/aim from this; apply your own dead zone and sensitivity |
| `gesture`, `held_ms`, `raw`, `confidence`, `hand` | the **primary gesture hand**, same as v1, so one-hand logic keeps working. `hand.side` says which hand it is. With two gesture hands, the primary is the right hand, or the left when only the left is visible |
| `latency_ms` | time spent in tracking + classification for this frame |

### `event` (on changes only)

```json
{"type":"event","seq":1043,"t":1763879000.1567,"event":"start","gesture":"fist","hand":"right","role":"gestures","confidence":0.94}
{"type":"event","seq":1101,"t":1763879002.0901,"event":"end","gesture":"fist","hand":"right","role":"gestures","held_ms":1933.4}
{"type":"event","seq":1180,"t":1763879004.7012,"event":"swipe","direction":"left","hand":"right","role":"gestures"}
```

| event | when |
|---|---|
| `start` | the debounced gesture became an action gesture (not `none`/`neutral`) |
| `end` | an action gesture stopped; `held_ms` is its total duration |
| `swipe` | a sideways thumb flick; `direction` is `left` or `right` from the user's point of view |

Every event carries `hand` (`left`/`right`) and that hand's `role`. Both
hands send `start`/`end`, so the resolver can use two-hand combinations
(e.g. camera-hand fist = freeze the camera while the other hand mines) or
ignore the camera hand's events. Swipes only come from `gestures` hands,
since the camera hand moves around on purpose.

Events for a frame are sent **before** that frame's `frame` message.
Switching directly between two gestures sends `end` then `start`.

Use events for discrete actions (place block, next hotbar slot, toggle
mining) and `frame` for continuous ones (look/aim from `offset`, "is the fist
still held").

## Gesture labels

Labels come from the user's calibration, so they can be anything. The default
calibration records:

| label | deck gesture |
|---|---|
| `fist` | closed fist |
| `point` | point |
| `open_palm` | open palm (also the "stop" palm) |
| `neutral` | relaxed hand; recorded so idle hands are not read as gestures. Never an action |
| — | `swipe` events = thumb swipe |
| — | `hand.offset` = palm offset |

`none` is reserved: no hand, or a pose that is not close to anything the user
recorded.

## Left / right hand

`hands.left` / `hands.right` are always the user's real hands. (MediaPipe's
raw label, passed through as `hand.handedness`, is reversed on the mirrored
feed, so do not use it to pick a side.) On top of MediaPipe's label:
if both hands get the same label, they are assigned by screen position, and a
hand that stays in place keeps its side even if its label flickers for a
frame. Crossing the arms can still swap them. `gesturecraft-vision check`
draws L / R on each hand; if they are wrong on someone's setup, they run every
command with `--swap-hands`.

Gesture samples are recorded with one hand and mirrored, so either hand
recognizes the same gestures.

## Not provided by this module

- Walking (lean / tilt forward) needs body or head pose, which the deck lists
  as "Face/Pose only if a user needs them". Not implemented yet.
- Context, the rule table, safety confirmations, toggles, and virtual
  keyboard/mouse input are on the resolver side.

## Changes from v1

- `hello`: `v` is 2; added `roles`, `max_hands`.
- `frame`: added `hands` (per-hand state), `look`, and `hand.side`. The v1
  top-level fields are unchanged and describe the primary gesture hand.
- `event`: added `hand` and `role`. `start`/`end` now also come from the
  camera hand; filter on `role == "gestures"` to get v1 behaviour.

## Testing without a webcam or the mod

```bash
gesturecraft-vision run --camera some_video.mp4 --no-preview   # video instead of webcam
gesturecraft-vision listen --events                            # prints what the mod would receive
```

Minimal Java client:

```java
try (Socket s = new Socket("127.0.0.1", 4765);
     BufferedReader in = new BufferedReader(new InputStreamReader(s.getInputStream(), StandardCharsets.UTF_8))) {
    String line;
    while ((line = in.readLine()) != null) {
        JsonObject msg = JsonParser.parseString(line).getAsJsonObject();  // Gson ships with Minecraft
        switch (msg.get("type").getAsString()) {
            case "event" -> { /* start / end / swipe */ }
            case "frame" -> { /* gesture, held_ms, hand.offset */ }
        }
    }
}
```

Read the socket on its own thread and hand results to the game thread.
