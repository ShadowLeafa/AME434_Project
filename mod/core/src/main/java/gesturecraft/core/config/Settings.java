package gesturecraft.core.config;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParseException;
import com.google.gson.JsonParser;

import java.util.ArrayList;
import java.util.List;

/**
 * Connection, look and HUD settings ({@code settings.json}). Field names match the JSON keys.
 * Missing keys keep their defaults.
 */
public final class Settings {

    private static final Gson GSON = new GsonBuilder().setPrettyPrinting().disableHtmlEscaping().create();

    public Vision vision = new Vision();
    public Status status = new Status();
    public Look look = new Look();
    public Cursor cursor = new Cursor();
    public Hud hud = new Hud();
    /** Release everything when no vision frame arrived for this long. */
    public int watchdog_ms = 1000;
    /** Client ticks a tapped movement key (jump) stays down. 2 ticks = 100 ms. */
    public int tap_ticks = 2;
    /** Minecraft pauses when its window loses focus; off by default so the vision window can be clicked. */
    public boolean disable_pause_on_lost_focus = true;

    public static final class Vision {
        public String host = "127.0.0.1";
        public int port = 4765;
    }

    /** Status stream for the overlay / logging (see mod/docs/STATUS.md). */
    public static final class Status {
        public boolean enabled = true;
        public String host = "127.0.0.1";
        public int port = 4766;
    }

    public static final class Look {
        /** "smooth" (joystick) or "snap" (fixed turns, for unsteady hands). */
        public String mode = "smooth";
        /** Offsets smaller than this are ignored. */
        public double dead_zone = 0.06;
        /** Offset that gives full speed. */
        public double full_speed_at = 0.40;
        /** Response curve exponent: 1 = linear, higher = finer control near the centre. */
        public double curve = 1.4;
        /** Degrees per second at full offset. */
        public double yaw_speed = 200;
        public double pitch_speed = 140;
        public boolean invert_y = false;
        /**
         * How the hand offset is smoothed: "one_euro" (steady when the hand is still, almost no lag
         * when it moves fast), "exponential" (fixed lag of {@code smoothing_ms}) or "none".
         */
        public String filter = "one_euro";
        /** One Euro filter: smoothing while the hand is still, Hz. Lower = steadier, laggier. */
        public double min_cutoff_hz = 1.0;
        /** One Euro filter: how quickly smoothing drops away as the hand speeds up. Higher = snappier. */
        public double beta = 4.0;
        /** Exponential filter time constant on the hand offset, ms (0 = off). */
        public double smoothing_ms = 60;
        /** Stop turning the moment the hand is back inside the dead zone, without waiting for the filter. */
        public boolean instant_stop = true;
        /** Snap mode: degrees per snap, and the horizontal offset that triggers one. */
        public double snap_angle = 45;
        public double snap_threshold = 0.35;
        /** Camera-hand gestures that freeze looking (so making them does not jerk the view). */
        public List<String> freeze_gestures = new ArrayList<>(List.of("fist", "point"));

        /**
         * True when every value equals the defaults that shipped before the One Euro filter, i.e. a
         * settings.json written by an older version and never edited.
         */
        boolean isUntouchedV1() {
            return "smooth".equals(mode) && dead_zone == 0.08 && full_speed_at == 0.45 && curve == 1.6
                    && yaw_speed == 160 && pitch_speed == 110 && !invert_y && smoothing_ms == 60
                    && snap_angle == 45 && snap_threshold == 0.35
                    && List.of("fist", "point").equals(freeze_gestures);
        }
    }

    public static final class Cursor {
        /** GUI pixels per second at full offset. */
        public double speed = 420;
        public double dead_zone = 0.06;
        public double full_speed_at = 0.4;
        public double curve = 1.5;
    }

    public static final class Hud {
        public boolean enabled = true;
        /** Small box showing where the camera hand is relative to its resting spot and dead zone. */
        public boolean look_indicator = true;
    }

    public static Settings parse(String json) {
        try {
            Settings s = GSON.fromJson(json, Settings.class);
            return s == null ? new Settings() : s.fillNulls();
        } catch (JsonParseException e) {
            return new Settings();
        }
    }

    /** Look keys added after the first release; a file without any of them predates them. */
    private static final List<String> LOOK_KEYS_V2 = List.of("filter", "min_cutoff_hz", "beta", "instant_stop");

    /**
     * When {@code json} is a settings file whose {@code look} section still holds the old built-in
     * defaults (written on first start by an older version, never edited), returns the file with
     * that section replaced by the current defaults and every other value kept. Otherwise null.
     */
    public static String upgradeUntouchedLook(String json) {
        if (json == null) {
            return null;
        }
        try {
            JsonElement root = JsonParser.parseString(json);
            if (!root.isJsonObject() || !root.getAsJsonObject().has("look")
                    || !root.getAsJsonObject().get("look").isJsonObject()) {
                return null;
            }
            JsonObject look = root.getAsJsonObject().getAsJsonObject("look");
            for (String k : LOOK_KEYS_V2) {
                if (look.has(k)) {
                    return null;
                }
            }
            Settings s = parse(json);
            if (!s.look.isUntouchedV1()) {
                return null;
            }
            s.look = new Look();
            return s.toJson();
        } catch (JsonParseException | IllegalStateException e) {
            return null;
        }
    }

    public String toJson() {
        return GSON.toJson(this);
    }

    private Settings fillNulls() {
        if (vision == null) {
            vision = new Vision();
        }
        if (status == null) {
            status = new Status();
        }
        if (look == null) {
            look = new Look();
        }
        if (look.freeze_gestures == null) {
            look.freeze_gestures = new ArrayList<>();
        }
        if (cursor == null) {
            cursor = new Cursor();
        }
        if (hud == null) {
            hud = new Hud();
        }
        return this;
    }
}
