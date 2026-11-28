package gesturecraft.core.protocol;

/**
 * One hand as seen in a vision {@code frame} message ({@code hands.left} / {@code hands.right}).
 *
 * @param side      the user's real hand: {@code "left"} or {@code "right"}
 * @param role      {@code "camera"} or {@code "gestures"}
 * @param gesture   debounced gesture label, {@code "none"} when not a trained pose
 * @param heldMs    how long this hand has held {@link #gesture}
 * @param offsetX   palm offset from the hand's resting position, +x = right (roughly -1..1)
 * @param offsetY   palm offset, +y = down
 */
public record HandState(String side, String role, String gesture, double heldMs, double offsetX, double offsetY,
                        boolean hasOffset) {

    public boolean isCamera() {
        return Roles.CAMERA.equals(role);
    }
}
