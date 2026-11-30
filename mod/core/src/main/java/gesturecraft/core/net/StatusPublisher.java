package gesturecraft.core.net;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import gesturecraft.core.resolve.ActionRecord;
import gesturecraft.core.resolve.Resolver;
import gesturecraft.core.rules.Action;
import gesturecraft.core.rules.Context;
import gesturecraft.core.state.GameState;

import java.util.Locale;
import java.util.Map;
import java.util.function.Consumer;

/**
 * Turns resolver state into the status stream messages described in mod/docs/STATUS.md:
 * {@code hello} on connect, {@code status} when something changes (and twice a second),
 * {@code action} whenever the resolver does something. This is the hook for the overlay.
 */
public final class StatusPublisher {

    public static final int VERSION = 1;
    private static final Gson GSON = new GsonBuilder().serializeNulls().disableHtmlEscaping().create();

    private final Consumer<String> out;
    private String lastStatus;
    private long lastSentMs;

    public StatusPublisher(Consumer<String> out) {
        this.out = out;
    }

    public static String hello() {
        JsonObject o = new JsonObject();
        o.addProperty("type", "hello");
        o.addProperty("v", VERSION);
        o.addProperty("source", "gesturecraft-mod");
        JsonArray ctx = new JsonArray();
        for (Context c : Context.values()) {
            ctx.add(c.id());
        }
        o.add("contexts", ctx);
        JsonObject actions = new JsonObject();
        for (Action a : Action.values()) {
            actions.addProperty(a.id(), a.description());
        }
        o.add("actions", actions);
        return GSON.toJson(o);
    }

    /** Sends a {@code status} message if anything changed, or every 500 ms as a heartbeat. */
    public void maybeSendStatus(Resolver r, boolean visionConnected, long nowMs) {
        String body = GSON.toJson(statusBody(r, visionConnected));
        if (body.equals(lastStatus) && nowMs - lastSentMs < 500) {
            return;
        }
        lastStatus = body;
        lastSentMs = nowMs;
        JsonObject o = GSON.fromJson(body, JsonObject.class);
        o.addProperty("t", nowMs / 1000.0);
        out.accept(GSON.toJson(o));
    }

    public void sendAction(ActionRecord rec, long nowMs) {
        JsonObject o = new JsonObject();
        o.addProperty("type", "action");
        o.addProperty("t", nowMs / 1000.0);
        o.addProperty("phase", rec.phase().name().toLowerCase(Locale.ROOT));
        o.addProperty("action", rec.action().id());
        o.addProperty("context", rec.context() == null ? null : rec.context().id());
        o.addProperty("gesture", rec.gesture());
        o.addProperty("hand", rec.hand());
        if (rec.latencyMs() >= 0) {
            o.addProperty("latency_ms", Math.round(rec.latencyMs() * 10) / 10.0);
        } else {
            o.add("latency_ms", null);
        }
        o.addProperty("detail", rec.detail());
        out.accept(GSON.toJson(o));
    }

    static JsonObject statusBody(Resolver r, boolean visionConnected) {
        JsonObject o = new JsonObject();
        o.addProperty("type", "status");
        o.addProperty("v", VERSION);
        o.addProperty("enabled", r.enabled());
        o.addProperty("vision", visionConnected);
        o.addProperty("context", r.context().id());
        o.addProperty("locked", r.lockedContext() == null ? null : r.lockedContext().id());
        o.addProperty("pending_confirm", r.pendingConfirm());
        double progress = r.pendingProgress();
        if (progress >= 0) {
            o.addProperty("pending_progress", Math.round(progress * 10) / 10.0);
        } else {
            o.add("pending_progress", null);
        }
        JsonArray active = new JsonArray();
        r.activeActions().forEach(active::add);
        o.add("active", active);
        o.add("mapping", mapping(r.currentMapping()));
        o.add("camera_hand", mapping(r.rules().cameraHandMapping()));
        o.add("modes", modes(r));
        GameState g = r.gameState();
        JsonObject game = new JsonObject();
        game.addProperty("in_game", g.inGame());
        game.addProperty("screen", g.screen().name().toLowerCase(Locale.ROOT));
        game.addProperty("target", g.target().name().toLowerCase(Locale.ROOT));
        game.addProperty("target_id", g.targetId());
        game.addProperty("entity", g.entity() == null ? null : g.entity().name().toLowerCase(Locale.ROOT));
        game.addProperty("held_item", g.heldItem());
        game.addProperty("food_level", g.foodLevel());
        game.addProperty("in_water", g.inWater());
        game.addProperty("has_shield", g.hasShield());
        o.add("game", game);
        return o;
    }

    /** Mode of every action in the current mapping and the camera hand's, e.g. {@code "place":"repeat"}. */
    private static JsonObject modes(Resolver r) {
        JsonObject o = new JsonObject();
        for (Action a : r.currentMapping().values()) {
            if (a != Action.NONE) {
                o.addProperty(a.id(), r.rules().mode(a).name().toLowerCase(Locale.ROOT));
            }
        }
        for (Action a : r.rules().cameraHandMapping().values()) {
            if (a != Action.NONE) {
                o.addProperty(a.id(), r.rules().mode(a).name().toLowerCase(Locale.ROOT));
            }
        }
        return o;
    }

    private static JsonObject mapping(Map<String, Action> m) {
        JsonObject o = new JsonObject();
        m.forEach((k, v) -> o.addProperty(k, v.id()));
        return o;
    }
}
