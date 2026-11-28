package gesturecraft.core.resolve;

import gesturecraft.core.rules.Key;

import java.util.ArrayList;
import java.util.EnumMap;
import java.util.Iterator;
import java.util.List;
import java.util.Map;

/**
 * Counts down tapped keys (jump): a tap keeps the key down for a few client ticks, then it is
 * released. Kept out of the Minecraft glue so it can be unit tested.
 */
public final class KeyPulses {

    private final EnumMap<Key, Integer> left = new EnumMap<>(Key.class);

    /** (Re)start a pulse of {@code ticks} ticks for {@code key}. */
    public void start(Key key, int ticks) {
        left.put(key, Math.max(1, ticks));
    }

    /** Forget a pulse (the key is now held for real). */
    public void cancel(Key key) {
        left.remove(key);
    }

    public boolean isEmpty() {
        return left.isEmpty();
    }

    /** Keys with a pulse still running. */
    public List<Key> keys() {
        return new ArrayList<>(left.keySet());
    }

    public void clear() {
        left.clear();
    }

    /** Call once per tick. @return the keys whose pulse just ended, to be released */
    public List<Key> tick() {
        List<Key> expired = new ArrayList<>();
        for (Iterator<Map.Entry<Key, Integer>> it = left.entrySet().iterator(); it.hasNext(); ) {
            Map.Entry<Key, Integer> e = it.next();
            // Read the entry before it.remove(): an EnumMap entry is unusable once removed.
            Key key = e.getKey();
            int n = e.getValue() - 1;
            if (n <= 0) {
                it.remove();
                expired.add(key);
            } else {
                e.setValue(n);
            }
        }
        return expired;
    }
}
