package gesturecraft.core.config;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonParseException;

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
        public double dead_zone = 0.08;
        /** Offset that gives full speed. */
        public double full_speed_at = 0.45;
        /** Response curve exponent: 1 = linear, higher = finer control near the centre. */
        public double curve = 1.6;
        /** Degrees per second at full offset. */
        public double yaw_speed = 160;
        public double pitch_speed = 110;
        public boolean invert_y = false;
        /** Low-pass filter time constant on the hand offset, ms (0 = off). */
        public double smoothing_ms = 60;
        /** Snap mode: degrees per snap, and the horizontal offset that triggers one. */
        public double snap_angle = 45;
        public double snap_threshold = 0.35;
        /** Camera-hand gestures that freeze looking (so making them does not jerk the view). */
        public List<String> freeze_gestures = new ArrayList<>(List.of("fist", "point"));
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
    }

    public static Settings parse(String json) {
        try {
            Settings s = GSON.fromJson(json, Settings.class);
            return s == null ? new Settings() : s.fillNulls();
        } catch (JsonParseException e) {
            return new Settings();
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
