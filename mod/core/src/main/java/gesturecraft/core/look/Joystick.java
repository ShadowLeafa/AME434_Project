package gesturecraft.core.look;

/** Turns a palm offset into a joystick-style speed with a dead zone and a response curve. */
public final class Joystick {

    private Joystick() {
    }

    /**
     * @param x        offset, +right
     * @param y        offset, +down
     * @param deadZone radius ignored around the rest position
     * @param fullAt   radius that gives full speed
     * @param curve    exponent applied to the 0..1 magnitude (1 = linear)
     * @return {@code {vx, vy}}, each in -1..1, pointing the same way as the offset
     */
    public static double[] shape(double x, double y, double deadZone, double fullAt, double curve) {
        double m = Math.hypot(x, y);
        if (m <= deadZone || m == 0) {
            return new double[]{0, 0};
        }
        double span = Math.max(1e-6, fullAt - deadZone);
        double n = Math.min(1.0, (m - deadZone) / span);
        double scaled = Math.pow(n, Math.max(0.1, curve));
        return new double[]{x / m * scaled, y / m * scaled};
    }

    /** Exponential smoothing factor for a time step, given a time constant in ms (0 = no smoothing). */
    public static double alpha(double dtSec, double timeConstantMs) {
        if (timeConstantMs <= 0) {
            return 1.0;
        }
        return 1.0 - Math.exp(-dtSec * 1000.0 / timeConstantMs);
    }
}
