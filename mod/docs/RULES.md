# Rule table (`rules.json`)

The rule table decides what each gesture does in each game situation. It is a
plain JSON file so a player, teammate or caregiver can change it without
touching code. The mod writes the defaults on first start to

```
.minecraft/config/gesturecraft/rules.json        (normal launcher)
mod/run/config/gesturecraft/rules.json           (./gradlew runClient)
```

Edit it, then press **F9** in game to reload. If you never edited the file,
a new version of the mod replaces it with its new defaults on start
(an edited file is always left alone; delete it to get the new defaults). Mistakes never stop the mod:
bad entries are skipped and listed in the log (`latest.log`, lines starting
`[GestureCraft] rules.json:`) and the HUD shows how many there were. If the
whole file is broken JSON, the built-in defaults are used. Delete the file to
get the defaults back.

## Contexts

| id | when |
|---|---|
| `looking_at_mob` | the crosshair is on an entity |
| `food_and_hungry` | holding food that you can eat right now |
| `looking_at_block` | the crosshair is on a block within reach |
| `in_water` | touching water |
| `default` | none of the above |
| `inventory_open` | any inventory / container screen (always wins) |
| `menu` | chat, pause menu, death screen... gestures do nothing |

When several gameplay contexts apply, the first one in `context_priority`
wins. A new gameplay context must hold for `safety.context_stable_ms`
(150 ms) before gestures follow it, so a mob flickering past the crosshair
does not change what your fist does.

## Gestures

Keys are the labels from your calibration (`fist`, `point`, `open_palm`, or
any label you recorded) plus `swipe_left` / `swipe_right` (or `swipe` for
both). Gameplay contexts inherit any gesture they do not list from `default`;
use `"none"` to switch one off. `inventory_open` does not inherit.

`camera_hand` maps gestures of the hand that looks around (default: left).
These work the same in every gameplay context and do nothing in screens.

## Actions

| action | default mode | what it does |
|---|---|---|
| `mine` | hold | hold attack: break blocks |
| `attack` | repeat | attack / swing, again every 650 ms while held |
| `place` | repeat | right click: place block, again every 250 ms while held |
| `use` | tap | right click once: use item |
| `use_hold` | hold | hold right click: draw bow, raise shield |
| `eat` | hold | hold right click until eaten |
| `jump` | tap | jump once |
| `swim_up` | hold | hold jump |
| `swim_down`, `sneak` | hold | hold sneak |
| `shield_or_back_off` | hold | raise a shield if you have one, else walk backwards |
| `walk_forward`, `walk_back`, `strafe_left`, `strafe_right`, `sprint_forward` | hold | movement |
| `hotbar_next`, `hotbar_prev` | tap | change hotbar slot |
| `open_inventory` | tap | open the inventory |
| `drop_item` | tap | drop the held item |
| `inventory_click` | tap | left click at the cursor: pick up / put down |
| `inventory_right_click` | tap | right click: split stack / place one |
| `quick_move` | tap | shift-click the slot under the cursor |
| `close_inventory` | tap | close the screen |
| `move_cursor` | continuous | the cursor follows this hand while the gesture is held |
| `none` | | nothing |

`hold` actions start when the gesture starts and stop when it ends. Their
meaning is fixed when they start: if you are mining and a mob walks into the
crosshair, you keep mining until you open your hand. The same goes for
`repeat` actions (below).

## Modes

```json
"modes": { "mine": "hold", "walk_forward": "toggle", "attack": "repeat", "place": "repeat" }
```

| mode | works for | what happens |
|---|---|---|
| `tap` | every action | fires once when the gesture starts |
| `hold` | hold actions (mine, eat, walk...) | key held down from gesture start to gesture end |
| `toggle` | hold actions | one gesture turns it on, the next turns it off |
| `repeat` | `attack`, `place`, `use`, `jump`, `hotbar_next`, `hotbar_prev`, `drop_item`, `inventory_right_click`, `quick_move` | fires once, then again and again while the gesture is held |

`toggle` lets nobody strain to keep a pose (deck: "toggle, not hold").
Opening a screen, pausing (F8) or losing the vision stream turns every
toggle off and stops every hold and repeat.

### Repeat ("hold to repeat")

```json
"repeat": {
  "delay_ms": 600,
  "every_ms": 250,
  "per_action": {
    "attack": { "delay_ms": 650, "every_ms": 650 }
  }
}
```

A `repeat` action fires as soon as the gesture starts, like `tap`. If the
gesture is still held after `delay_ms` it fires again, then every
`every_ms` until the gesture ends, like holding down a mouse button. The
delay means a normal quick gesture still fires only once. `per_action`
overrides the timing for one action; attack defaults to 650 ms, about a
sword's cooldown, so each hit lands at full strength. `every_ms` cannot go
below 50 ms (one game tick).

Repeats are careful:

- They only fire while the newest camera frame still shows the gesture. If
  the hand drops out of view the repeat waits instead of firing blind.
- If an attack repeat moves onto a villager, player or pet (anything that
  needs `confirm_attack_protected_ms`), it stops. Release and hold again to
  confirm.
- An action with a `confirm_ms` hold fires for the first time once the hold
  is confirmed, then repeats.
- A swipe has no "held" time, so a repeat action on a swipe fires once.
- `inventory_click`, `open_inventory` and `close_inventory` cannot repeat
  (picking up and putting down again and again is never what you want).

Opening the inventory with the camera hand while repeating place stops it at
once, like every other held action.

## Safety

```json
"confirm_ms": { "drop_item": 800 },
"safety": { "confirm_attack_protected_ms": 800, "context_stable_ms": 150 }
```

- `confirm_ms`: the gesture must be held this long before the action fires.
  Releasing early cancels it. A swipe cannot be held, so a swipe mapped to an
  action with a confirm does nothing.
- `confirm_attack_protected_ms`: attacking (or mining) a villager, wandering
  trader, player, tamed pet or player-built iron golem needs this hold.
- The action bar says "Keep holding to ..." while a confirm is pending, and
  the HUD shows a progress bar until it fires.

## Lock ("stop palm")

```json
"lock": { "gesture": "open_palm", "hold_ms": 1000 }
```

Holding the gesture hand's open palm for 1 s locks the current context: the
HUD shows `[locked]` and gestures keep that meaning ("I'm mining, even if a
mob walks by"). Hold it again to unlock. Inventory screens still work while
locked. `"gesture": "none"` turns the lock off.

The hold only counts when the gesture is not already doing a held action.
In water the open palm is *swim up*, facing a mob it is *shield*, and those
are held for as long as you need, so holding the palm there never locks or
unlocks. Lock from a context where the palm is a tap (jump), such as
`looking_at_block` or `default`.

## Default mapping

This is the deck's adaptive mapping (slide 6), with the changes noted:

| gesture | block | mob | food & hungry | inventory | water | nothing |
|---|---|---|---|---|---|---|
| fist | mine (hold) | attack (repeat) | eat | pick up / put down | swim down | attack (repeat) |
| point | place (repeat) | — | — | move cursor | — | place (repeat) |
| open palm | jump | shield / back off | jump | close | swim up | jump |
| camera-hand offset | look | look | look | move cursor | look | look |
| swipe right / left | next / previous slot | same | same | shift-click / right click | same | same |
| camera-hand fist | walk forward (toggle) | | | | | |
| camera-hand point | open inventory | | | | | |

Changes from the deck: survival inventories have no tabs, so the inventory
swipe does shift-click / right click instead of "next tab". Walking by
leaning needs body tracking, which the vision module does not have yet, so a
camera-hand fist toggles walking forward for now. The camera hand's fist and
point also freeze looking around while you make them (`look.freeze_gestures`
in `settings.json`), so forming the gesture does not jerk the view.
