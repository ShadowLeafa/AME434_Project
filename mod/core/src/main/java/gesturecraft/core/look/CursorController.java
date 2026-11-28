package gesturecraft.core.look;

import gesturecraft.core.config.Settings;

/** Moves the mouse cursor in inventory screens, joystick-style, from a palm offset. */
public final class CursorController {

    private final Settings.Cursor s;

    public CursorController(Settings.Cursor settings) {
        this.s = settings;
    }

    /** @return {@code {dx, dy}} in GUI pixels for this frame */
    public double[] update(boolean active, double x, double y, double dtSec) {
        if (!active) {
            return new double[]{0, 0};
        }
        double dt = Math.max(0, Math.min(dtSec, 0.1));
        double[] v = Joystick.shape(x, y, s.dead_zone, s.full_speed_at, s.curve);
        return new double[]{v[0] * s.speed * dt, v[1] * s.speed * dt};
    }
}
