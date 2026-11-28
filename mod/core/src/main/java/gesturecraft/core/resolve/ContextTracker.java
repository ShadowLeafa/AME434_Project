package gesturecraft.core.resolve;

import gesturecraft.core.rules.Context;
import gesturecraft.core.state.GameState;

import java.util.List;

/**
 * Keeps the context stable: a new gameplay context must hold for {@code stableMs} before
 * gestures follow it (deck: "context must hold for a few frames before switching"), and a
 * locked context stays until unlocked. Screens (inventory, menus) always switch at once.
 */
final class ContextTracker {

    private List<Context> priority;
    private int stableMs;
    private Context current = Context.MENU;
    private Context candidate;
    private long candidateSince;
    private Context locked;

    ContextTracker(List<Context> priority, int stableMs) {
        configure(priority, stableMs);
    }

    void configure(List<Context> priority, int stableMs) {
        this.priority = priority;
        this.stableMs = stableMs;
    }

    Context update(GameState s, long nowMs) {
        Context detected = ContextDetector.detect(s, priority);
        if (!detected.isGameplay()) {
            candidate = null;
            current = detected;
            return current;
        }
        if (locked != null) {
            candidate = null;
            current = locked;
            return current;
        }
        if (!current.isGameplay() || detected == current) {
            candidate = null;
            current = detected;
            return current;
        }
        if (detected != candidate) {
            candidate = detected;
            candidateSince = nowMs;
        }
        if (nowMs - candidateSince >= stableMs) {
            current = detected;
            candidate = null;
        }
        return current;
    }

    Context current() {
        return current;
    }

    Context locked() {
        return locked;
    }

    /** @return true if now locked, false if now unlocked (or nothing to lock) */
    boolean toggleLock() {
        if (locked != null) {
            locked = null;
            return false;
        }
        if (current.isGameplay()) {
            locked = current;
            return true;
        }
        return false;
    }

    void unlock() {
        locked = null;
    }
}
