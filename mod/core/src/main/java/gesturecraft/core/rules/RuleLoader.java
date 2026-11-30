package gesturecraft.core.rules;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.ArrayList;
import java.util.EnumMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Reads {@code rules.json}. Bad entries are skipped with a warning instead of failing, so a typo
 * made by a user or caregiver never stops the mod from starting.
 *
 * <p>Gameplay contexts inherit every gesture they do not list from {@code default}; use
 * {@code "none"} to switch a gesture off in one context. {@code inventory_open} does not inherit.
 */
public final class RuleLoader {

    public static final String DEFAULT_RESOURCE = "/gesturecraft/default-rules.json";

    /**
     * SHA-256 (line endings normalized to \n) of every earlier built-in {@code rules.json}. A file
     * on disk matching one of these was never edited, so the mod may swap in the new defaults.
     */
    private static final List<String> OLD_DEFAULT_SHA256 = List.of(
            "a6dd8073120ebea11b14cf4da2e4612da053ebffcf81d7c4dba4ef89a003f560" // v1, 2026-11-27
    );

    private RuleLoader() {
    }

    public static String defaultJson() {
        try (InputStream in = RuleLoader.class.getResourceAsStream(DEFAULT_RESOURCE)) {
            if (in == null) {
                throw new IllegalStateException("missing " + DEFAULT_RESOURCE);
            }
            return new String(in.readAllBytes(), StandardCharsets.UTF_8);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    /** True if {@code json} is an older built-in default that nobody edited (safe to replace). */
    public static boolean isUntouchedOldDefault(String json) {
        if (json == null) {
            return false;
        }
        // Same text whatever line endings git or an editor gave it (CRLF on Windows), BOM or not.
        String norm = json.replace("\r", "");
        if (norm.startsWith("\uFEFF")) {
            norm = norm.substring(1);
        }
        try {
            byte[] d = MessageDigest.getInstance("SHA-256").digest(norm.getBytes(StandardCharsets.UTF_8));
            return OLD_DEFAULT_SHA256.contains(HexFormat.of().formatHex(d));
        } catch (NoSuchAlgorithmException e) {
            return false;
        }
    }

    public static RuleTable defaults() {
        return parse(defaultJson());
    }

    public static RuleTable parse(String json) {
        List<String> warn = new ArrayList<>();
        JsonObject root;
        try {
            root = JsonParser.parseString(json).getAsJsonObject();
        } catch (RuntimeException e) {
            RuleTable d = defaults();
            List<String> w = new ArrayList<>();
            w.add("rules file is not valid JSON (" + e.getMessage() + "); using built-in defaults");
            return withWarnings(d, w);
        }

        // ---- context priority
        List<Context> priority = new ArrayList<>();
        if (root.has("context_priority") && root.get("context_priority").isJsonArray()) {
            for (JsonElement e : root.getAsJsonArray("context_priority")) {
                Context c = Context.fromId(e.getAsString());
                if (c == null || !c.isGameplay()) {
                    warn.add("context_priority: '" + e.getAsString() + "' is not a gameplay context, skipped");
                } else if (!priority.contains(c)) {
                    priority.add(c);
                }
            }
        }
        for (Context c : List.of(Context.LOOKING_AT_MOB, Context.FOOD_AND_HUNGRY, Context.LOOKING_AT_BLOCK,
                Context.IN_WATER, Context.DEFAULT)) {
            if (!priority.contains(c)) {
                priority.add(c);
            }
        }
        // default always last: it always applies
        priority.remove(Context.DEFAULT);
        priority.add(Context.DEFAULT);

        // ---- per-context mappings
        Map<Context, Map<String, Action>> raw = new EnumMap<>(Context.class);
        JsonObject ctxs = root.has("contexts") && root.get("contexts").isJsonObject()
                ? root.getAsJsonObject("contexts") : new JsonObject();
        for (Map.Entry<String, JsonElement> e : ctxs.entrySet()) {
            Context c = Context.fromId(e.getKey());
            if (c == null) {
                warn.add("contexts: unknown context '" + e.getKey() + "', skipped");
                continue;
            }
            if (!e.getValue().isJsonObject()) {
                warn.add("contexts." + e.getKey() + ": expected an object");
                continue;
            }
            raw.put(c, mapping("contexts." + e.getKey(), e.getValue().getAsJsonObject(), c, warn));
        }
        Map<Context, Map<String, Action>> contexts = new EnumMap<>(Context.class);
        Map<String, Action> base = raw.getOrDefault(Context.DEFAULT, Map.of());
        for (Context c : Context.values()) {
            Map<String, Action> m = new LinkedHashMap<>();
            if (c.isGameplay() && c != Context.DEFAULT) {
                m.putAll(base);
            }
            m.putAll(raw.getOrDefault(c, Map.of()));
            contexts.put(c, m);
        }

        Map<String, Action> camera = root.has("camera_hand") && root.get("camera_hand").isJsonObject()
                ? mapping("camera_hand", root.getAsJsonObject("camera_hand"), Context.DEFAULT, warn)
                : new LinkedHashMap<>();

        // ---- modes
        Map<Action, Mode> modes = new EnumMap<>(Action.class);
        if (root.has("modes") && root.get("modes").isJsonObject()) {
            for (Map.Entry<String, JsonElement> e : root.getAsJsonObject("modes").entrySet()) {
                Action a = Action.fromId(e.getKey());
                Mode m = parseMode(e.getValue().getAsString());
                if (a == null || a == Action.NONE) {
                    warn.add("modes: unknown action '" + e.getKey() + "'");
                } else if (m == null) {
                    warn.add("modes." + e.getKey() + ": use \"tap\", \"hold\", \"toggle\" or \"repeat\"");
                } else if (!modeAllowed(a, m)) {
                    warn.add("modes." + e.getKey() + ": " + a.id() + " cannot be " + m.name().toLowerCase(Locale.ROOT));
                } else {
                    modes.put(a, m);
                }
            }
        }

        // ---- confirm holds
        Map<Action, Integer> confirm = new EnumMap<>(Action.class);
        if (root.has("confirm_ms") && root.get("confirm_ms").isJsonObject()) {
            for (Map.Entry<String, JsonElement> e : root.getAsJsonObject("confirm_ms").entrySet()) {
                Action a = Action.fromId(e.getKey());
                if (a == null || a == Action.NONE) {
                    warn.add("confirm_ms: unknown action '" + e.getKey() + "'");
                } else {
                    confirm.put(a, Math.max(0, intOf(e.getValue(), 0)));
                }
            }
        }

        JsonObject safety = obj(root, "safety");
        int confirmProtected = Math.max(0, intOf(safety.get("confirm_attack_protected_ms"), 800));
        int stable = Math.max(0, intOf(safety.get("context_stable_ms"), 150));

        JsonObject lock = obj(root, "lock");
        String lockGesture = lock.has("gesture") && lock.get("gesture").isJsonPrimitive()
                ? lock.get("gesture").getAsString() : "open_palm";
        if (lockGesture.isBlank() || lockGesture.equals("none")) {
            lockGesture = null;
        }
        int lockHold = Math.max(100, intOf(lock.get("hold_ms"), 1000));

        // ---- repeat timing
        JsonObject rep = obj(root, "repeat");
        Repeat repeat = repeatOf(rep, Repeat.DEFAULT);
        Map<Action, Repeat> perAction = new EnumMap<>(Action.class);
        for (Map.Entry<String, JsonElement> e : obj(rep, "per_action").entrySet()) {
            Action a = Action.fromId(e.getKey());
            if (a == null || a == Action.NONE) {
                warn.add("repeat.per_action: unknown action '" + e.getKey() + "'");
            } else if (!a.repeatable()) {
                warn.add("repeat.per_action." + e.getKey() + ": " + a.id() + " cannot repeat");
            } else if (!e.getValue().isJsonObject()) {
                warn.add("repeat.per_action." + e.getKey() + ": expected {\"delay_ms\": ..., \"every_ms\": ...}");
            } else {
                perAction.put(a, repeatOf(e.getValue().getAsJsonObject(), repeat));
            }
        }

        return new RuleTable(priority, contexts, camera, modes, confirm, confirmProtected, stable, lockGesture,
                lockHold, repeat, perAction, warn);
    }

    private static Map<String, Action> mapping(String where, JsonObject o, Context c, List<String> warn) {
        Map<String, Action> m = new LinkedHashMap<>();
        for (Map.Entry<String, JsonElement> e : o.entrySet()) {
            String gesture = e.getKey().trim();
            if (gesture.equals("swipe")) {
                // "swipe" alone = both directions
                Action a = action(where, gesture, e.getValue(), c, warn);
                if (a != null) {
                    m.putIfAbsent(RuleTable.SWIPE_LEFT, a);
                    m.putIfAbsent(RuleTable.SWIPE_RIGHT, a);
                }
                continue;
            }
            Action a = action(where, gesture, e.getValue(), c, warn);
            if (a != null) {
                m.put(gesture, a);
            }
        }
        return m;
    }

    private static Action action(String where, String gesture, JsonElement v, Context c, List<String> warn) {
        if (!v.isJsonPrimitive()) {
            warn.add(where + "." + gesture + ": expected an action name");
            return null;
        }
        Action a = Action.fromId(v.getAsString());
        if (a == null) {
            warn.add(where + "." + gesture + ": unknown action '" + v.getAsString() + "'");
            return null;
        }
        if (!a.allowedIn(c)) {
            warn.add(where + "." + gesture + ": '" + a.id() + "' does not work in " + c.id() + ", skipped");
            return null;
        }
        return a;
    }

    private static boolean modeAllowed(Action a, Mode m) {
        if (a.defaultMode() == Mode.CONTINUOUS || m == Mode.CONTINUOUS) {
            return a.defaultMode() == m;
        }
        if (m == Mode.TAP) {
            return true;
        }
        if (m == Mode.REPEAT) {
            return a.repeatable();
        }
        // HOLD / TOGGLE need something that can be held.
        return a.defaultMode() == Mode.HOLD;
    }

    private static Mode parseMode(String s) {
        return switch (s.trim().toLowerCase(Locale.ROOT)) {
            case "tap" -> Mode.TAP;
            case "hold" -> Mode.HOLD;
            case "toggle" -> Mode.TOGGLE;
            case "repeat" -> Mode.REPEAT;
            default -> null;
        };
    }

    private static Repeat repeatOf(JsonObject o, Repeat fallback) {
        return new Repeat(intOf(o.get("delay_ms"), fallback.delayMs()), intOf(o.get("every_ms"), fallback.everyMs()));
    }

    private static JsonObject obj(JsonObject root, String key) {
        return root.has(key) && root.get(key).isJsonObject() ? root.getAsJsonObject(key) : new JsonObject();
    }

    private static int intOf(JsonElement e, int def) {
        if (e != null && e.isJsonPrimitive() && e.getAsJsonPrimitive().isNumber()) {
            return (int) Math.round(e.getAsDouble());
        }
        return def;
    }

    private static RuleTable withWarnings(RuleTable t, List<String> extra) {
        List<String> w = new ArrayList<>(extra);
        w.addAll(t.warnings());
        Map<Context, Map<String, Action>> ctx = new EnumMap<>(Context.class);
        for (Context c : Context.values()) {
            ctx.put(c, t.mappingFor(c));
        }
        Map<Action, Mode> modes = new EnumMap<>(Action.class);
        Map<Action, Integer> confirm = new EnumMap<>(Action.class);
        for (Action a : Action.values()) {
            if (t.mode(a) != a.defaultMode()) {
                modes.put(a, t.mode(a));
            }
            if (t.confirmMs(a) > 0) {
                confirm.put(a, t.confirmMs(a));
            }
        }
        return new RuleTable(t.priority(), ctx, t.cameraHandMapping(), modes, confirm, t.confirmProtectedMs(),
                t.contextStableMs(), t.lockGesture(), t.lockHoldMs(), t.defaultRepeat(), t.repeatPerAction(), w);
    }
}
