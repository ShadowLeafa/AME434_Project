package gesturecraft.core.rules;

/** How an action follows the gesture that triggers it. */
public enum Mode {
    /** Happens once when the gesture starts. */
    TAP,
    /** Active from gesture start until the gesture ends. */
    HOLD,
    /** Gesture start turns it on; the next start of the same action turns it off. */
    TOGGLE,
    /** Runs every frame while the gesture is held (cursor movement). */
    CONTINUOUS
}
