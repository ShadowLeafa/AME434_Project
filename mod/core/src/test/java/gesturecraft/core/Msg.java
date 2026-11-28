package gesturecraft.core;

import gesturecraft.core.protocol.HandState;
import gesturecraft.core.protocol.VisionMessage;

import java.util.LinkedHashMap;
import java.util.Map;

/** Builders for vision messages in tests. Default roles: left = camera, right = gestures. */
public final class Msg {

    private Msg() {
    }

    public static VisionMessage.Event start(String gesture) {
        return start("right", gesture);
    }

    public static VisionMessage.Event start(String hand, String gesture) {
        return new VisionMessage.Event(0, 0, "start", gesture, null, hand, role(hand), 0);
    }

    public static VisionMessage.Event startAt(String gesture, double tSec) {
        return new VisionMessage.Event(0, tSec, "start", gesture, null, "right", "gestures", 0);
    }

    public static VisionMessage.Event end(String gesture) {
        return end("right", gesture);
    }

    public static VisionMessage.Event end(String hand, String gesture) {
        return new VisionMessage.Event(0, 0, "end", gesture, null, hand, role(hand), 0);
    }

    public static VisionMessage.Event swipe(String direction) {
        return new VisionMessage.Event(0, 0, "swipe", null, direction, "right", "gestures", 0);
    }

    public static HandState hand(String side, String gesture, double heldMs, double ox, double oy) {
        return new HandState(side, role(side), gesture, heldMs, ox, oy, true);
    }

    /** Frame with only the gesture (right) hand. */
    public static VisionMessage.Frame frame(String gesture, double heldMs) {
        Map<String, HandState> hands = new LinkedHashMap<>();
        hands.put("right", hand("right", gesture, heldMs, 0, 0));
        return new VisionMessage.Frame(0, 0, hands, false, 0, 0, 1);
    }

    /** Frame with the camera (left) hand at an offset, plus an optional gesture hand. */
    public static VisionMessage.Frame look(String cameraGesture, double x, double y, HandState gestureHand) {
        Map<String, HandState> hands = new LinkedHashMap<>();
        hands.put("left", hand("left", cameraGesture, 1000, x, y));
        if (gestureHand != null) {
            hands.put(gestureHand.side(), gestureHand);
        }
        return new VisionMessage.Frame(0, 0, hands, true, x, y, 1);
    }

    private static String role(String hand) {
        return hand.equals("left") ? "camera" : "gestures";
    }
}
