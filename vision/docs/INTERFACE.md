# Gesture stream interface (vision → game)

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
{"type":"hello","v":1,"profile":"default","gestures":["fist","neutral","open_palm","point"],"non_action":["none","neutral"],"swipe":true}
```

| field | meaning |
|---|---|
| `v` | protocol version (currently 1) |
| `profile` | which user's calibration is loaded |
| `gestures` | every label the classifier can output (from calibration; user-defined, so do not hard-code) |
| `non_action` | labels that should never trigger an action |
| `swipe` | whether `swipe` events will be sent |

### `frame` (every processed camera frame, ~30 Hz)

```json
{"type":"frame","seq":1042,"t":1763879000.1234,"gesture":"fist","held_ms":640.0,"raw":"fist","confidence":0.94,
 "hand":{"handedness":"Right","palm":[0.52,0.47],"offset":[0.04,-0.06]},"latency_ms":11.8}
```

| field | meaning |
|---|---|
| `seq` | frame counter, increases by 1 |
| `t` | capture time, Unix seconds |
| `gesture` | **debounced** gesture: what the resolver should use. `none` when no hand or the pose is not a trained gesture |
| `held_ms` | how long `gesture` has been continuously held. Use for confirm holds and the 1 s "stop palm" lock |
| `raw` | this frame's classifier output before debouncing (for debugging/overlay) |
| `confidence` | k-NN vote share for `raw`, 0..1 |
| `hand` | `null` when no hand is visible |
| `hand.palm` | palm centre in image coordinates, 0..1, origin top-left, image already mirrored (x grows to the user's right) |
| `hand.offset` | palm position relative to the user's calibrated resting position, roughly −1..1 per axis. +x = right, +y = down. This drives "palm offset → look around"; apply your own dead zone and sensitivity |
| `latency_ms` | time spent in tracking + classification for this frame |

### `event` (on changes only)

```json
{"type":"event","seq":1043,"t":1763879000.1567,"event":"start","gesture":"fist","confidence":0.94}
{"type":"event","seq":1101,"t":1763879002.0901,"event":"end","gesture":"fist","held_ms":1933.4}
{"type":"event","seq":1180,"t":1763879004.7012,"event":"swipe","direction":"left"}
```

| event | when |
|---|---|
| `start` | the debounced gesture became an action gesture (not `none`/`neutral`) |
| `end` | an action gesture stopped; `held_ms` is its total duration |
| `swipe` | a sideways thumb flick; `direction` is `left` or `right` from the user's point of view |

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

## Not provided by this module

- Walking (lean / tilt forward) needs body or head pose, which the deck lists
  as "Face/Pose only if a user needs them". Not implemented yet.
- Context, the rule table, safety confirmations, toggles, and virtual
  keyboard/mouse input are on the resolver side.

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
