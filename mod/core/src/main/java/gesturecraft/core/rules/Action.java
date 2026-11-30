package gesturecraft.core.rules;

import java.util.List;
import java.util.Locale;

/**
 * Everything a gesture can be mapped to in the rule table. Rule files use the lowercase id,
 * e.g. {@code "mine"} or {@code "hotbar_next"}.
 */
public enum Action {
    NONE(Mode.TAP, Scope.ANY, "do nothing"),

    // ---- in the world
    MINE(Mode.HOLD, Scope.GAMEPLAY, "hold attack: break blocks", Key.ATTACK),
    ATTACK(Mode.TAP, Scope.GAMEPLAY, "one attack / swing", Key.ATTACK),
    PLACE(Mode.TAP, Scope.GAMEPLAY, "place block / use item once", Key.USE),
    USE(Mode.TAP, Scope.GAMEPLAY, "use item once (same as place)", Key.USE),
    USE_HOLD(Mode.HOLD, Scope.GAMEPLAY, "hold use: draw bow, block, eat", Key.USE),
    EAT(Mode.HOLD, Scope.GAMEPLAY, "hold use until eaten", Key.USE),
    JUMP(Mode.TAP, Scope.GAMEPLAY, "jump once", Key.JUMP),
    SWIM_UP(Mode.HOLD, Scope.GAMEPLAY, "hold jump: swim up", Key.JUMP),
    SWIM_DOWN(Mode.HOLD, Scope.GAMEPLAY, "hold sneak: swim down", Key.SNEAK),
    SNEAK(Mode.HOLD, Scope.GAMEPLAY, "sneak", Key.SNEAK),
    /** Raises a shield if the player has one, otherwise walks backwards. */
    SHIELD_OR_BACK_OFF(Mode.HOLD, Scope.GAMEPLAY, "shield, or step back without one"),
    WALK_FORWARD(Mode.HOLD, Scope.GAMEPLAY, "walk forward", Key.FORWARD),
    WALK_BACK(Mode.HOLD, Scope.GAMEPLAY, "walk backward", Key.BACK),
    STRAFE_LEFT(Mode.HOLD, Scope.GAMEPLAY, "step left", Key.LEFT),
    STRAFE_RIGHT(Mode.HOLD, Scope.GAMEPLAY, "step right", Key.RIGHT),
    SPRINT_FORWARD(Mode.HOLD, Scope.GAMEPLAY, "sprint forward", Key.SPRINT, Key.FORWARD),
    HOTBAR_NEXT(Mode.TAP, Scope.GAMEPLAY, "next hotbar slot"),
    HOTBAR_PREV(Mode.TAP, Scope.GAMEPLAY, "previous hotbar slot"),
    OPEN_INVENTORY(Mode.TAP, Scope.GAMEPLAY, "open inventory", Key.INVENTORY),
    DROP_ITEM(Mode.TAP, Scope.GAMEPLAY, "drop held item", Key.DROP),

    // ---- in an inventory / container screen
    INVENTORY_CLICK(Mode.TAP, Scope.SCREEN, "left click: pick up / put down"),
    INVENTORY_RIGHT_CLICK(Mode.TAP, Scope.SCREEN, "right click: split stack / place one"),
    QUICK_MOVE(Mode.TAP, Scope.SCREEN, "shift-click: move stack across"),
    CLOSE_INVENTORY(Mode.TAP, Scope.SCREEN, "close the screen"),
    MOVE_CURSOR(Mode.CONTINUOUS, Scope.SCREEN, "cursor follows this hand");

    /** Where an action is valid. */
    public enum Scope { ANY, GAMEPLAY, SCREEN }

    private final Mode defaultMode;
    private final Scope scope;
    private final String description;
    private final List<Key> keys;

    Action(Mode defaultMode, Scope scope, String description, Key... keys) {
        this.defaultMode = defaultMode;
        this.scope = scope;
        this.description = description;
        this.keys = List.of(keys);
    }

    public Mode defaultMode() {
        return defaultMode;
    }

    public Scope scope() {
        return scope;
    }

    public String description() {
        return description;
    }

    /** Keys held (HOLD/TOGGLE) or pressed (TAP). Empty for actions with special handling. */
    public List<Key> keys() {
        return keys;
    }

    /**
     * True for one-shot actions that make sense to fire again and again while the gesture is held
     * ({@link Mode#REPEAT}). Opening / closing screens and the inventory left click (pick up, then
     * put down again) are left out on purpose.
     */
    public boolean repeatable() {
        return switch (this) {
            case ATTACK, PLACE, USE, JUMP, HOTBAR_NEXT, HOTBAR_PREV, DROP_ITEM, INVENTORY_RIGHT_CLICK, QUICK_MOVE -> true;
            default -> false;
        };
    }

    public String id() {
        return name().toLowerCase(Locale.ROOT);
    }

    public boolean allowedIn(Context c) {
        return switch (scope) {
            case ANY -> true;
            case GAMEPLAY -> c.isGameplay();
            case SCREEN -> c == Context.INVENTORY_OPEN;
        };
    }

    public static Action fromId(String id) {
        if (id == null) {
            return null;
        }
        String raw = id.trim();
        if (raw.isEmpty() || raw.equals("—") || raw.equals("-")) {
            return NONE;
        }
        String norm = raw.toLowerCase(Locale.ROOT).replace('-', '_').replace(' ', '_');
        for (Action a : values()) {
            if (a.id().equals(norm)) {
                return a;
            }
        }
        return null;
    }
}
