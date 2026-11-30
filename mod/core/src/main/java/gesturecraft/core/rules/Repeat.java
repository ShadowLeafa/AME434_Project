package gesturecraft.core.rules;

/**
 * Timing of a {@link Mode#REPEAT} action: the first repeat comes {@code delayMs} after the gesture
 * started (so a quick gesture still fires only once), then one every {@code everyMs}.
 */
public record Repeat(int delayMs, int everyMs) {

    /** Fastest allowed repeat: one game tick. */
    public static final int MIN_EVERY_MS = 50;

    public static final Repeat DEFAULT = new Repeat(600, 250);

    public Repeat {
        delayMs = Math.max(0, delayMs);
        everyMs = Math.max(MIN_EVERY_MS, everyMs);
    }
}
