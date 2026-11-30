# Status stream (mod → overlay)

The mod publishes what it is doing so the overlay / settings UI, a logger or
the user study tools can show "the current context and what each gesture will
do right now" without being inside Minecraft.

- TCP **127.0.0.1:4766**, newline-delimited JSON, mod → client only
  (`settings.json` → `status.port`, `status.enabled`).
- Any number of clients. A client that stops reading is dropped. Reconnect
  if the socket closes. Ignore unknown types and fields.
- Quick look: `gesturecraft-vision listen --port 4766`.

## `hello` (on connect)

```json
{"type":"hello","v":1,"source":"gesturecraft-mod",
 "contexts":["default","looking_at_block","looking_at_mob","food_and_hungry","in_water","inventory_open","menu"],
 "actions":{"mine":"hold attack: break blocks","attack":"one attack / swing", "...": "..."}}
```

## `status` (when anything changes, and every 0.5 s)

```json
{"type":"status","v":1,"enabled":true,"vision":true,
 "context":"looking_at_block","locked":null,"pending_confirm":null,"pending_progress":null,"active":["mine"],
 "mapping":{"fist":"mine","point":"place","open_palm":"jump","swipe_right":"hotbar_next","swipe_left":"hotbar_prev"},
 "camera_hand":{"fist":"walk_forward","point":"open_inventory"},
 "modes":{"mine":"hold","place":"repeat","jump":"tap","hotbar_next":"tap","hotbar_prev":"tap","walk_forward":"toggle","open_inventory":"tap"},
 "game":{"in_game":true,"screen":"none","target":"block","target_id":"minecraft:stone","entity":null,
         "held_item":"minecraft:iron_pickaxe","food_level":20,"in_water":false,"has_shield":false},
 "t":1764288000.512}
```

| field | meaning |
|---|---|
| `enabled` | false while paused with F8 |
| `vision` | connected to the vision process |
| `context` | context gestures currently follow (see RULES.md) |
| `locked` | context locked with the stop palm, or null |
| `pending_confirm` | action waiting for a confirm hold, or null |
| `pending_progress` | how far that confirm hold is, 0..1 (one decimal), or null |
| `active` | held, repeating, continuous and toggled-on actions |
| `modes` | how each mapped action follows its gesture: `tap`, `hold`, `toggle`, `repeat` or `continuous` |
| `mapping` | what each gesture does in `context` right now |
| `game.entity` | `hostile`, `passive`, `protected` or `other` when `target` is `entity` |

## `action` (every time the resolver does something)

```json
{"type":"action","t":1764288000.533,"phase":"start","action":"mine","context":"looking_at_block",
 "gesture":"fist","hand":"right","latency_ms":41.7,"detail":null}
```

`phase` is one of `tap`, `start`, `repeat`, `end`, `toggle_on`,
`toggle_off`, `confirm_pending`, `confirm_cancelled`, `lock`, `unlock`,
`release_all`, `blocked`. `detail` explains `release_all` ("screen opened",
"vision disconnected"...), `blocked` and confirms.

A `repeat`-mode action (RULES.md, "Modes") sends `start` when it first fires,
one `repeat` each time it fires again while the gesture is held (`detail` is
the count so far, e.g. `"3"`) and `end` when the gesture ends (`detail` is the
total, e.g. `"5x"`). `repeat` lines carry no `latency_ms` and are not new
gestures, so testmode does not count them as presses or false activations.

`latency_ms` is the time from the camera capturing the frame that triggered
the action (the vision event's `t`) to the mod pressing the key. Both
processes run on the same computer, so their clocks agree. It starts after
debouncing; `gesturecraft-vision testmode` uses these `action` lines and
`t` to measure the full **input latency ≤ 300 ms** target from gesture onset
(vision/README.md, "Testing mode").

The core dry run (`gradlew -p core run`) publishes this stream too, on the
same port (`--status-port 0` turns it off).
