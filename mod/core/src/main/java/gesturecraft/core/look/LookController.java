package gesturecraft.core.look;

import gesturecraft.core.config.Settings;

/**
 * Camera control from the camera hand's offset. Called once per rendered frame.
 * Smooth mode works like a joystick; snap mode turns in fixed steps (deck: "snap-turn option"
 * for users whose hand position is hard to hold steady).
 */
public final class LookController {

    private final Settings.Look s;
    private double fx;
    private double fy;
    private boolean filtered;
    private boolean snapArmed = true;

    public LookController(Settings.Look settings) {
        this.s = settings;
    }

    /**
     * @param active false when there is no fresh look input (hand not visible, frozen, screen open)
     * @return {@code {dYaw, dPitch}} in degrees for this frame. +yaw turns right, +pitch looks down.
     */
    public double[] update(boolean active, double x, double y, double dtSec) {
        if (!active) {
            filtered = false;
            snapArmed = true;
            return new double[]{0, 0};
        }
        double dt = Math.max(0, Math.min(dtSec, 0.1));
        if (!filtered) {
            fx = x;
            fy = y;
            filtered = true;
        } else {
            double a = Joystick.alpha(dt, s.smoothing_ms);
            fx += (x - fx) * a;
            fy += (y - fy) * a;
        }
        double ySign = s.invert_y ? -1 : 1;
        if ("snap".equalsIgnoreCase(s.mode)) {
            double dYaw = 0;
            if (snapArmed && Math.abs(fx) >= s.snap_threshold) {
                dYaw = Math.signum(fx) * s.snap_angle;
                snapArmed = false;
            } else if (Math.abs(fx) < s.dead_zone) {
                snapArmed = true;
            }
            double[] v = Joystick.shape(0, fy, s.dead_zone, s.full_speed_at, s.curve);
            return new double[]{dYaw, v[1] * s.pitch_speed * dt * ySign};
        }
        double[] v = Joystick.shape(fx, fy, s.dead_zone, s.full_speed_at, s.curve);
        return new double[]{v[0] * s.yaw_speed * dt, v[1] * s.pitch_speed * dt * ySign};
    }
}
