package gesturecraft.core.look;

import gesturecraft.core.config.Settings;

import java.util.Locale;

/**
 * Camera control from the camera hand's offset. Called once per rendered frame.
 * Smooth mode works like a joystick; snap mode turns in fixed steps (deck: "snap-turn option"
 * for users whose hand position is hard to hold steady).
 *
 * <p>The offset is filtered once per camera frame (about 30 Hz), not per rendered frame, so the
 * filter sees the hand's real speed. The default One Euro filter smooths hard while the hand is
 * still and gets out of the way when it moves quickly, so starting and stopping a turn feel
 * immediate while a held turn stays steady.
 */
public final class LookController {

    /** Camera frames further apart than this (hand lost and found again) restart the filter. */
    private static final double MAX_SAMPLE_GAP_S = 0.25;

    private final Settings.Look s;
    private final OneEuroFilter euroX;
    private final OneEuroFilter euroY;
    private double fx;
    private double fy;
    private boolean filtered;
    private double lastSampleT = Double.NaN;
    /** Clock for callers that do not pass a sample time: every call is a new sample. */
    private double clock;
    private boolean snapArmed = true;
    private boolean turning;

    public LookController(Settings.Look settings) {
        this.s = settings;
        this.euroX = new OneEuroFilter(settings.min_cutoff_hz, settings.beta);
        this.euroY = new OneEuroFilter(settings.min_cutoff_hz, settings.beta);
    }

    /** Same as {@link #update(boolean, double, double, double, double)} with every call a new sample. */
    public double[] update(boolean active, double x, double y, double dtSec) {
        return update(active, x, y, Double.NaN, dtSec);
    }

    /**
     * @param active  false when there is no fresh look input (hand not visible, frozen, screen open)
     * @param sampleT capture time of the camera frame {@code x, y} came from, seconds. The filter
     *                steps only when it changes; {@code NaN} = treat every call as a new sample
     * @param dtSec   time since the previous rendered frame
     * @return {@code {dYaw, dPitch}} in degrees for this frame. +yaw turns right, +pitch looks down.
     */
    public double[] update(boolean active, double x, double y, double sampleT, double dtSec) {
        if (!active) {
            reset();
            return new double[]{0, 0};
        }
        double dt = Math.max(0, Math.min(dtSec, 0.1));
        if (Double.isNaN(sampleT)) {
            clock += dt;
            sampleT = clock;
        }
        filter(x, y, sampleT);

        double ySign = s.invert_y ? -1 : 1;
        // The filter lags a little behind the hand; when the hand is already back at rest, stop now
        // instead of drifting on for the length of that lag.
        boolean resting = s.instant_stop && Math.hypot(x, y) <= s.dead_zone;
        if ("snap".equalsIgnoreCase(s.mode)) {
            double dYaw = 0;
            if (snapArmed && Math.abs(fx) >= s.snap_threshold) {
                dYaw = Math.signum(fx) * s.snap_angle;
                snapArmed = false;
            } else if (Math.abs(fx) < s.dead_zone) {
                snapArmed = true;
            }
            double[] v = resting ? new double[]{0, 0} : Joystick.shape(0, fy, s.dead_zone, s.full_speed_at, s.curve);
            turning = v[1] != 0;
            return new double[]{dYaw, v[1] * s.pitch_speed * dt * ySign};
        }
        double[] v = resting ? new double[]{0, 0} : Joystick.shape(fx, fy, s.dead_zone, s.full_speed_at, s.curve);
        turning = v[0] != 0 || v[1] != 0;
        return new double[]{v[0] * s.yaw_speed * dt, v[1] * s.pitch_speed * dt * ySign};
    }

    /** Whether the last {@link #update} turned the view (for the in-game indicator). */
    public boolean turning() {
        return turning;
    }

    private void reset() {
        filtered = false;
        snapArmed = true;
        turning = false;
        lastSampleT = Double.NaN;
        euroX.reset();
        euroY.reset();
    }

    private void filter(double x, double y, double t) {
        if (filtered && t == lastSampleT) {
            return; // same camera frame as last render frame
        }
        double sdt = filtered ? t - lastSampleT : 0;
        if (!filtered || sdt <= 0 || sdt > MAX_SAMPLE_GAP_S) {
            fx = x;
            fy = y;
            euroX.reset();
            euroY.reset();
            euroX.filter(x, 0);
            euroY.filter(y, 0);
            filtered = true;
            lastSampleT = t;
            return;
        }
        lastSampleT = t;
        String f = s.filter == null ? "one_euro" : s.filter.toLowerCase(Locale.ROOT);
        switch (f) {
            case "none", "off" -> {
                fx = x;
                fy = y;
            }
            case "exponential", "exp" -> {
                double a = Joystick.alpha(sdt, s.smoothing_ms);
                fx += (x - fx) * a;
                fy += (y - fy) * a;
            }
            default -> {
                fx = euroX.filter(x, sdt);
                fy = euroY.filter(y, sdt);
            }
        }
    }
}
