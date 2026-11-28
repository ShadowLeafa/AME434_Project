package gesturecraft.core.resolve;

import gesturecraft.core.rules.Action;
import gesturecraft.core.rules.Context;

/**
 * Something the resolver did, for the HUD, the status stream and latency logging.
 *
 * @param latencyMs time from camera capture of the triggering frame to this action, or -1
 */
public record ActionRecord(Phase phase, Action action, Context context, String gesture, String hand,
                           double latencyMs, String detail) {

    public enum Phase {
        /** One-shot action fired. */
        TAP,
        /** Held / continuous action began. */
        START,
        /** Held / continuous action ended. */
        END,
        TOGGLE_ON,
        TOGGLE_OFF,
        /** Risky action waiting for the gesture to be held longer. */
        CONFIRM_PENDING,
        CONFIRM_CANCELLED,
        /** Context locked / unlocked with the stop palm. */
        LOCK,
        UNLOCK,
        /** Everything released (vision lost, screen opened, paused...). {@code detail} says why. */
        RELEASE_ALL,
        /** A mapped action could not run; {@code detail} says why. */
        BLOCKED
    }
}
