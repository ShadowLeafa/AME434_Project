package gesturecraft.core.protocol;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Parses vision stream lines. Unknown message types and fields are ignored, as the
 * interface requires, and so is any line that is not valid JSON.
 */
public final class MessageParser {

    private MessageParser() {
    }

    /** @return the message, or {@code null} for an unknown type or a malformed line */
    public static VisionMessage parse(String line) {
        if (line == null || line.isBlank()) {
            return null;
        }
        JsonObject o;
        try {
            JsonElement e = JsonParser.parseString(line);
            if (!e.isJsonObject()) {
                return null;
            }
            o = e.getAsJsonObject();
        } catch (RuntimeException ex) {
            return null;
        }
        try {
            return switch (str(o, "type", "")) {
                case "hello" -> hello(o);
                case "frame" -> frame(o);
                case "event" -> event(o);
                default -> null;
            };
        } catch (RuntimeException ex) {
            return null;
        }
    }

    private static VisionMessage.Hello hello(JsonObject o) {
        Map<String, String> roles = new HashMap<>();
        if (o.has("roles") && o.get("roles").isJsonObject()) {
            for (Map.Entry<String, JsonElement> e : o.getAsJsonObject("roles").entrySet()) {
                if (e.getValue().isJsonPrimitive()) {
                    roles.put(e.getKey(), e.getValue().getAsString());
                }
            }
        }
        return new VisionMessage.Hello((int) num(o, "v", 1), str(o, "profile", "default"), strList(o, "gestures"),
                strList(o, "non_action"), roles, (int) num(o, "max_hands", 1));
    }

    private static VisionMessage.Frame frame(JsonObject o) {
        Map<String, HandState> hands = new LinkedHashMap<>();
        JsonElement handsEl = o.get("hands");
        if (handsEl != null && handsEl.isJsonObject()) {
            for (String side : new String[]{Roles.LEFT, Roles.RIGHT}) {
                JsonElement h = handsEl.getAsJsonObject().get(side);
                if (h != null && h.isJsonObject()) {
                    hands.put(side, hand(side, h.getAsJsonObject()));
                }
            }
        } else {
            // Protocol v1: only the top-level primary hand.
            String gesture = str(o, "gesture", "none");
            JsonElement hand = o.get("hand");
            if (hand != null && hand.isJsonObject()) {
                JsonObject h = hand.getAsJsonObject().deepCopy();
                h.addProperty("gesture", gesture);
                h.add("held_ms", o.get("held_ms"));
                String side = str(h, "side", Roles.RIGHT);
                if (!h.has("role")) {
                    h.addProperty("role", Roles.GESTURES);
                }
                hands.put(side, hand(side, h));
            }
        }
        double[] look = pair(o.get("look"));
        return new VisionMessage.Frame((long) num(o, "seq", 0), num(o, "t", 0), hands, look != null,
                look == null ? 0 : look[0], look == null ? 0 : look[1], num(o, "latency_ms", 0));
    }

    private static HandState hand(String side, JsonObject h) {
        double[] off = pair(h.get("offset"));
        return new HandState(side, str(h, "role", Roles.GESTURES), str(h, "gesture", "none"), num(h, "held_ms", 0),
                off == null ? 0 : off[0], off == null ? 0 : off[1], off != null);
    }

    private static VisionMessage.Event event(JsonObject o) {
        return new VisionMessage.Event((long) num(o, "seq", 0), num(o, "t", 0), str(o, "event", ""),
                str(o, "gesture", null), str(o, "direction", null), str(o, "hand", Roles.RIGHT),
                str(o, "role", Roles.GESTURES), num(o, "held_ms", 0));
    }

    // ------------------------------------------------------------- helpers
    private static String str(JsonObject o, String key, String def) {
        JsonElement e = o.get(key);
        return e != null && e.isJsonPrimitive() ? e.getAsString() : def;
    }

    private static double num(JsonObject o, String key, double def) {
        JsonElement e = o.get(key);
        if (e != null && e.isJsonPrimitive() && e.getAsJsonPrimitive().isNumber()) {
            return e.getAsDouble();
        }
        return def;
    }

    private static List<String> strList(JsonObject o, String key) {
        List<String> out = new ArrayList<>();
        JsonElement e = o.get(key);
        if (e != null && e.isJsonArray()) {
            for (JsonElement x : e.getAsJsonArray()) {
                if (x.isJsonPrimitive()) {
                    out.add(x.getAsString());
                }
            }
        }
        return out;
    }

    private static double[] pair(JsonElement e) {
        if (e == null || !e.isJsonArray()) {
            return null;
        }
        JsonArray a = e.getAsJsonArray();
        if (a.size() < 2 || !a.get(0).isJsonPrimitive() || !a.get(1).isJsonPrimitive()) {
            return null;
        }
        return new double[]{a.get(0).getAsDouble(), a.get(1).getAsDouble()};
    }
}
