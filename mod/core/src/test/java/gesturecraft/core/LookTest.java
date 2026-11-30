package gesturecraft.core;

import gesturecraft.core.config.Settings;
import gesturecraft.core.look.CursorController;
import gesturecraft.core.look.Joystick;
import gesturecraft.core.look.LookController;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.*;

class LookTest {

    @Test
    void deadZoneAndFullSpeed() {
        assertArrayEquals(new double[]{0, 0}, Joystick.shape(0.05, 0.0, 0.08, 0.45, 1.6), 1e-9);
        double[] full = Joystick.shape(0.9, 0.0, 0.08, 0.45, 1.6);
        assertEquals(1.0, full[0], 1e-9);
        double[] half = Joystick.shape(0.265, 0.0, 0.08, 0.45, 1.0);
        assertEquals(0.5, half[0], 1e-9);
        double[] diag = Joystick.shape(-0.5, 0.5, 0.08, 0.45, 1.0);
        assertTrue(diag[0] < 0 && diag[1] > 0);
        assertEquals(1.0, Math.hypot(diag[0], diag[1]), 1e-9);
    }

    @Test
    void smoothLookTurnsTowardsTheOffset() {
        Settings.Look s = new Settings.Look();
        s.filter = "none";
        LookController c = new LookController(s);
        double[] d = c.update(true, 0.9, 0.0, 0.5);
        // dt is capped at 0.1 s
        assertEquals(s.yaw_speed * 0.1, d[0], 1e-9);
        assertEquals(0, d[1], 1e-9);
        double[] up = c.update(true, 0, -0.9, 0.05);
        assertTrue(up[1] < 0, "hand up = look up (negative pitch)");
        s.invert_y = true;
        assertTrue(c.update(true, 0, -0.9, 0.05)[1] > 0);
        assertArrayEquals(new double[]{0, 0}, c.update(false, 0.9, 0.9, 0.05), 1e-9);
    }

    @Test
    void smoothingFiltersJumps() {
        Settings.Look s = new Settings.Look();
        s.filter = "exponential";
        s.smoothing_ms = 100;
        s.curve = 1;
        LookController c = new LookController(s);
        c.update(true, 0.0, 0.0, 0.016);
        double[] d = c.update(true, 0.9, 0.0, 0.016);
        double unfiltered = s.yaw_speed * 0.016;
        assertTrue(d[0] > 0 && d[0] < unfiltered * 0.5, "a sudden jump is eased in: " + d[0]);
    }

    @Test
    void snapTurnsOncePerFlick() {
        Settings.Look s = new Settings.Look();
        s.mode = "snap";
        s.filter = "none";
        LookController c = new LookController(s);
        assertEquals(45, c.update(true, 0.5, 0, 0.016)[0], 1e-9);
        assertEquals(0, c.update(true, 0.5, 0, 0.016)[0], 1e-9, "held: no repeat");
        assertEquals(0, c.update(true, 0.0, 0, 0.016)[0], 1e-9);
        assertEquals(-45, c.update(true, -0.5, 0, 0.016)[0], 1e-9, "re-armed after returning to centre");
    }

    @Test
    void cursorSpeed() {
        Settings.Cursor s = new Settings.Cursor();
        CursorController c = new CursorController(s);
        double[] d = c.update(true, 1.0, 0, 0.1);
        assertEquals(s.speed * 0.1, d[0], 1e-9);
        assertArrayEquals(new double[]{0, 0}, c.update(true, 0.01, 0.01, 0.1), 1e-9);
    }

    @Test
    void settingsParseKeepsDefaultsForMissingKeys() {
        Settings s = Settings.parse("{\"look\":{\"mode\":\"snap\"},\"vision\":{\"port\":5000}}");
        assertEquals("snap", s.look.mode);
        assertEquals(new Settings.Look().yaw_speed, s.look.yaw_speed);
        assertEquals(5000, s.vision.port);
        assertEquals("127.0.0.1", s.vision.host);
        assertEquals(4766, s.status.port);
        assertEquals(4765, Settings.parse("not json").vision.port);
        assertEquals(4765, Settings.parse(new Settings().toJson()).vision.port);
    }

    // ------------------------------------------------------------ snappier look (One Euro, instant stop)

    /** Feeds a 30 Hz camera stream; returns yaw degrees per second for each sample. */
    private static double[] yawRates(LookController c, double[] xs) {
        double[] out = new double[xs.length];
        for (int i = 0; i < xs.length; i++) {
            out[i] = c.update(true, xs[i], 0, 1000 + i / 30.0, 1 / 30.0)[0] * 30;
        }
        return out;
    }

    @Test
    void oneEuroIsSteadyWhenHeldAndQuickWhenMoving() {
        Settings.Look s = new Settings.Look();
        java.util.Random rnd = new java.util.Random(1);
        // Hand held still at 0.3 with tracking jitter.
        double[] held = new double[60];
        for (int i = 0; i < held.length; i++) {
            held[i] = 0.3 + rnd.nextGaussian() * 0.006;
        }
        double[] euro = yawRates(new LookController(s), held);
        Settings.Look raw = new Settings.Look();
        raw.filter = "none";
        double[] none = yawRates(new LookController(raw), held);
        assertTrue(spread(euro, 15) < spread(none, 15) * 0.5,
                "jitter at rest is smoothed: " + spread(euro, 15) + " vs " + spread(none, 15));

        // Quick flick from rest to 0.3: within 3 camera frames (100 ms) the turn is nearly full speed.
        double[] flick = {0, 0, 0, 0.1, 0.2, 0.3, 0.3, 0.3, 0.3};
        double[] e = yawRates(new LookController(s), flick);
        double full = Joystick.shape(0.3, 0, s.dead_zone, s.full_speed_at, s.curve)[0] * s.yaw_speed;
        assertTrue(e[7] > 0.85 * full, "reaches speed fast: " + e[7] + " of " + full);
        Settings.Look old = new Settings.Look();
        old.filter = "exponential";
        old.smoothing_ms = 60;
        double[] x = yawRates(new LookController(old), flick);
        assertTrue(e[6] > x[6], "faster than the old 60 ms filter");
    }

    @Test
    void stopsTheMomentTheHandIsBackAtRest() {
        Settings.Look s = new Settings.Look();
        LookController c = new LookController(s);
        double[] rates = yawRates(c, new double[]{0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.0, 0.0});
        assertTrue(rates[7] > 0);
        assertEquals(0, rates[8], 1e-9, "no drift after returning to the rest spot");
        assertFalse(c.turning());

        s.instant_stop = false;
        double[] lag = yawRates(new LookController(s), new double[]{0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.0});
        assertTrue(lag[8] >= 0, "without instant stop the filter may still be easing out");
    }

    @Test
    void filterStepsOncePerCameraFrameNotPerRenderFrame() {
        Settings.Look s = new Settings.Look();
        LookController c = new LookController(s);
        c.update(true, 0.0, 0, 10.0, 0.007);
        // Same camera frame rendered 5 times at 144 fps: the filtered value must not creep.
        double first = c.update(true, 0.3, 0, 10.033, 0.007)[0];
        for (int i = 0; i < 4; i++) {
            assertEquals(first, c.update(true, 0.3, 0, 10.033, 0.007)[0], 1e-12);
        }
        double next = c.update(true, 0.3, 0, 10.066, 0.007)[0];
        assertTrue(next > first, "moves on when the next camera frame arrives");
    }

    @Test
    void newDefaultsAreMoreResponsiveNearTheCentre() {
        Settings.Look s = new Settings.Look();
        double now = Joystick.shape(0.12, 0, s.dead_zone, s.full_speed_at, s.curve)[0] * s.yaw_speed;
        double before = Joystick.shape(0.12, 0, 0.08, 0.45, 1.6)[0] * 160;
        assertTrue(now > 3 * before, now + " vs " + before);
        assertTrue(s.yaw_speed <= 240, "still controllable");
    }

    @Test
    void untouchedOldLookSettingsGetTheNewDefaults() {
        String old = "{\n  \"vision\": {\"host\": \"127.0.0.1\", \"port\": 4999},\n"
                + "  \"look\": {\"mode\": \"smooth\", \"dead_zone\": 0.08, \"full_speed_at\": 0.45, \"curve\": 1.6,"
                + " \"yaw_speed\": 160.0, \"pitch_speed\": 110.0, \"invert_y\": false, \"smoothing_ms\": 60.0,"
                + " \"snap_angle\": 45.0, \"snap_threshold\": 0.35, \"freeze_gestures\": [\"fist\", \"point\"]},\n"
                + "  \"watchdog_ms\": 1500\n}";
        String up = Settings.upgradeUntouchedLook(old);
        assertNotNull(up);
        Settings s = Settings.parse(up);
        assertEquals(new Settings.Look().yaw_speed, s.look.yaw_speed);
        assertEquals("one_euro", s.look.filter);
        assertEquals(4999, s.vision.port, "other sections kept");
        assertEquals(1500, s.watchdog_ms);
        assertNull(Settings.upgradeUntouchedLook(up), "already new");

        assertNull(Settings.upgradeUntouchedLook(old.replace("\"yaw_speed\": 160.0", "\"yaw_speed\": 120.0")),
                "an edited look section is left alone");
        assertNull(Settings.upgradeUntouchedLook(new Settings().toJson()));
        assertNull(Settings.upgradeUntouchedLook("not json"));
        assertNull(Settings.upgradeUntouchedLook("{}"));
    }

    private static double spread(double[] v, int from) {
        double mean = 0;
        int n = 0;
        for (int i = from; i < v.length; i++) {
            mean += v[i];
            n++;
        }
        mean /= n;
        double sq = 0;
        for (int i = from; i < v.length; i++) {
            sq += (v[i] - mean) * (v[i] - mean);
        }
        return Math.sqrt(sq / n);
    }
}
