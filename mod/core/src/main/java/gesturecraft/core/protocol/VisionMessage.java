package gesturecraft.core.protocol;

import java.util.List;
import java.util.Map;

/** A parsed line from the vision stream (protocol v2, v1 compatible). */
public sealed interface VisionMessage {

    /** Sent once per connection. */
    record Hello(int version, String profile, List<String> gestures, List<String> nonAction,
                 Map<String, String> roles, int maxHands) implements VisionMessage {
    }

    /**
     * Sent for every camera frame (~30 Hz).
     *
     * @param t     capture time, Unix seconds
     * @param hands visible hands keyed by side ({@code "left"} / {@code "right"})
     * @param lookX camera-hand offset x, valid when {@code hasLook}
     */
    record Frame(long seq, double t, Map<String, HandState> hands, boolean hasLook, double lookX, double lookY,
                 double latencyMs) implements VisionMessage {
    }

    /**
     * A change: {@code start}/{@code end} of an action gesture, or a {@code swipe}.
     *
     * @param kind      {@code "start"}, {@code "end"} or {@code "swipe"}
     * @param gesture   gesture label (start / end)
     * @param direction {@code "left"} / {@code "right"} (swipe)
     */
    record Event(long seq, double t, String kind, String gesture, String direction, String hand, String role,
                 double heldMs) implements VisionMessage {

        public static final String START = "start";
        public static final String END = "end";
        public static final String SWIPE = "swipe";
    }
}
