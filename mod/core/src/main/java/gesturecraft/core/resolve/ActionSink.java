package gesturecraft.core.resolve;

import gesturecraft.core.rules.Key;

/**
 * Where resolved actions go. The mod implements this with Minecraft's key bindings; tests and the
 * dry run record or print the calls. All calls happen on the game thread.
 */
public interface ActionSink {

    /** Key goes down and stays down until {@link #release}. */
    void press(Key key);

    void release(Key key);

    /** One key-press event without holding (attack, use, open inventory, drop). */
    void click(Key key);

    /** Key down for a couple of ticks, then up (jump). */
    void tap(Key key);

    /** Move the hotbar selection by {@code delta} slots, wrapping around. */
    void hotbar(int delta);

    /** Mouse click at the cursor in the open screen. 0 = left, 1 = right. */
    void screenClick(int button);

    /** Shift-click the slot under the cursor. */
    void screenQuickMove();

    void closeScreen();
}
