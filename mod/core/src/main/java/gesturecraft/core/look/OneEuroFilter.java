package gesturecraft.core.look;

/**
 * One Euro filter (Casiez, Roussel and Vogel, CHI 2012): a low-pass filter whose cutoff rises with
 * the signal's speed. A still hand gets heavy smoothing (no jitter); a fast-moving hand gets
 * almost none (no lag).
 */
public final class OneEuroFilter {

    /** Cutoff for the speed estimate itself, Hz (the paper's usual value). */
    private static final double D_CUTOFF_HZ = 1.0;

    private final double minCutoffHz;
    private final double beta;
    private boolean init;
    private double x;
    private double dx;

    /**
     * @param minCutoffHz cutoff while still. Lower = steadier but laggier
     * @param beta        how much the cutoff rises per unit/s of speed. Higher = less lag when moving
     */
    public OneEuroFilter(double minCutoffHz, double beta) {
        this.minCutoffHz = Math.max(0.01, minCutoffHz);
        this.beta = Math.max(0, beta);
    }

    public void reset() {
        init = false;
        dx = 0;
    }

    /** Filters one sample taken {@code dtSec} after the previous one. */
    public double filter(double value, double dtSec) {
        if (!init || dtSec <= 0) {
            if (!init) {
                x = value;
                dx = 0;
                init = true;
            }
            return x;
        }
        double rawDx = (value - x) / dtSec;
        dx += (rawDx - dx) * alpha(dtSec, D_CUTOFF_HZ);
        double cutoff = minCutoffHz + beta * Math.abs(dx);
        x += (value - x) * alpha(dtSec, cutoff);
        return x;
    }

    static double alpha(double dtSec, double cutoffHz) {
        double tau = 1.0 / (2 * Math.PI * cutoffHz);
        return 1.0 / (1.0 + tau / dtSec);
    }
}
