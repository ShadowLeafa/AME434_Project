package gesturecraft.core;

import gesturecraft.core.resolve.KeyPulses;
import gesturecraft.core.rules.Key;
import org.junit.jupiter.api.Test;

import java.util.List;

import static org.junit.jupiter.api.Assertions.*;

/** Regression: the mod crashed ("Entry was removed") the first time a jump tap expired. */
class KeyPulsesTest {

    @Test
    void tapReleasesAfterItsTicks() {
        KeyPulses p = new KeyPulses();
        p.start(Key.JUMP, 2);
        assertEquals(List.of(), p.tick());
        assertEquals(List.of(Key.JUMP), p.tick());
        assertTrue(p.isEmpty());
        assertEquals(List.of(), p.tick());
    }

    @Test
    void severalKeysExpireInTheSameTick() {
        KeyPulses p = new KeyPulses();
        p.start(Key.JUMP, 1);
        p.start(Key.SNEAK, 1);
        p.start(Key.FORWARD, 3);
        assertEquals(List.of(Key.JUMP, Key.SNEAK), p.tick());
        assertEquals(List.of(Key.FORWARD), p.keys());
    }

    @Test
    void cancelAndRestart() {
        KeyPulses p = new KeyPulses();
        p.start(Key.JUMP, 2);
        p.cancel(Key.JUMP);
        assertEquals(List.of(), p.tick());
        p.start(Key.JUMP, 1);
        p.start(Key.JUMP, 3); // a second tap extends it
        assertEquals(List.of(), p.tick());
        assertEquals(List.of(), p.tick());
        assertEquals(List.of(Key.JUMP), p.tick());
    }
}
