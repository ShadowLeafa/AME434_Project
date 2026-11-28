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
        s.smoothing_ms = 0;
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
        s.smoothing_ms = 0;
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
        assertEquals(160, s.look.yaw_speed);
        assertEquals(5000, s.vision.port);
        assertEquals("127.0.0.1", s.vision.host);
        assertEquals(4766, s.status.port);
        assertEquals(4765, Settings.parse("not json").vision.port);
        assertEquals(4765, Settings.parse(new Settings().toJson()).vision.port);
    }
}
