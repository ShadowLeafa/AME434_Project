package gesturecraft.core.rules;

import java.util.Collections;
import java.util.EnumMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * The editable rule table: for each context, what each gesture does. Built by {@link RuleLoader}
 * from {@code rules.json}. Immutable.
 *
 * <p>Gesture keys are the vision module's labels ({@code fist}, {@code point}, {@code open_palm},
 * or any label the user calibrated) plus {@code swipe_left} / {@code swipe_right}.
 */
public final class RuleTable {

    public static final String SWIPE_LEFT = "swipe_left";
    public static final String SWIPE_RIGHT = "swipe_right";

    private final List<Context> priority;
    private final Map<Context, Map<String, Action>> contexts;
    private final Map<String, Action> cameraHand;
    private final Map<Action, Mode> modes;
    private final Map<Action, Integer> confirmMs;
    private final int confirmProtectedMs;
    private final int contextStableMs;
    private final String lockGesture;
    private final int lockHoldMs;
    private final List<String> warnings;

    RuleTable(List<Context> priority, Map<Context, Map<String, Action>> contexts, Map<String, Action> cameraHand,
              Map<Action, Mode> modes, Map<Action, Integer> confirmMs, int confirmProtectedMs, int contextStableMs,
              String lockGesture, int lockHoldMs, List<String> warnings) {
        this.priority = List.copyOf(priority);
        EnumMap<Context, Map<String, Action>> c = new EnumMap<>(Context.class);
        contexts.forEach((k, v) -> c.put(k, Collections.unmodifiableMap(new LinkedHashMap<>(v))));
        this.contexts = Collections.unmodifiableMap(c);
        this.cameraHand = Collections.unmodifiableMap(new LinkedHashMap<>(cameraHand));
        EnumMap<Action, Mode> m = new EnumMap<>(Action.class);
        m.putAll(modes);
        this.modes = Collections.unmodifiableMap(m);
        EnumMap<Action, Integer> cm = new EnumMap<>(Action.class);
        cm.putAll(confirmMs);
        this.confirmMs = Collections.unmodifiableMap(cm);
        this.confirmProtectedMs = confirmProtectedMs;
        this.contextStableMs = contextStableMs;
        this.lockGesture = lockGesture;
        this.lockHoldMs = lockHoldMs;
        this.warnings = List.copyOf(warnings);
    }

    /** Gameplay contexts in the order they win when several apply. */
    public List<Context> priority() {
        return priority;
    }

    /** What {@code gestureKey} does in {@code context}; {@link Action#NONE} if unmapped. */
    public Action actionFor(Context context, String gestureKey) {
        Map<String, Action> m = contexts.get(context);
        Action a = m == null ? null : m.get(gestureKey);
        return a == null ? Action.NONE : a;
    }

    /** What a camera-hand gesture does (context-free, only while no screen is open). */
    public Action cameraAction(String gestureKey) {
        Action a = cameraHand.get(gestureKey);
        return a == null ? Action.NONE : a;
    }

    /** Full mapping of a context, defaults included, for the HUD / overlay. */
    public Map<String, Action> mappingFor(Context context) {
        Map<String, Action> m = contexts.get(context);
        return m == null ? Map.of() : m;
    }

    public Map<String, Action> cameraHandMapping() {
        return cameraHand;
    }

    public Mode mode(Action a) {
        Mode m = modes.get(a);
        if (m == null) {
            return a.defaultMode();
        }
        return m;
    }

    /** Extra hold time before {@code a} fires, 0 = immediate. */
    public int confirmMs(Action a) {
        return confirmMs.getOrDefault(a, 0);
    }

    /** Hold time before attacking a villager, player, pet... 0 = no confirm. */
    public int confirmProtectedMs() {
        return confirmProtectedMs;
    }

    /** How long a new gameplay context must hold before gestures follow it. */
    public int contextStableMs() {
        return contextStableMs;
    }

    /** Gesture that locks / unlocks the current context when held, or {@code null} if disabled. */
    public String lockGesture() {
        return lockGesture;
    }

    public int lockHoldMs() {
        return lockHoldMs;
    }

    /** Problems found while loading (unknown actions, bad values). The table still works. */
    public List<String> warnings() {
        return warnings;
    }
}
