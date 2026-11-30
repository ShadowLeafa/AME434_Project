package gesturecraft.core;

import gesturecraft.core.rules.Action;
import gesturecraft.core.rules.Context;
import gesturecraft.core.rules.Mode;
import gesturecraft.core.rules.Repeat;
import gesturecraft.core.rules.RuleLoader;
import gesturecraft.core.rules.RuleTable;
import org.junit.jupiter.api.Test;

import static gesturecraft.core.rules.Action.*;
import static gesturecraft.core.rules.Context.*;
import static org.junit.jupiter.api.Assertions.*;

class RuleLoaderTest {

    @Test
    void defaultsLoadCleanly() {
        RuleTable t = RuleLoader.defaults();
        assertEquals(java.util.List.of(), t.warnings());
        assertEquals(DEFAULT, t.priority().get(t.priority().size() - 1));
        assertEquals("open_palm", t.lockGesture());
        assertEquals(1000, t.lockHoldMs());
        assertEquals(800, t.confirmProtectedMs());
        assertEquals(Mode.TOGGLE, t.mode(WALK_FORWARD));
        assertEquals(Mode.HOLD, t.mode(MINE));
        assertEquals(Mode.REPEAT, t.mode(ATTACK));
        assertEquals(Mode.REPEAT, t.mode(PLACE));
        assertEquals(Mode.TAP, t.mode(JUMP), "palm is also the lock gesture: jump stays one tap");
        assertEquals(new Repeat(600, 250), t.repeat(PLACE));
        assertEquals(new Repeat(650, 650), t.repeat(ATTACK));
    }

    @Test
    void repeatModeAndTiming() {
        RuleTable t = RuleLoader.parse("""
                {"modes": {"hotbar_next": "repeat", "inventory_click": "repeat", "mine": "repeat"},
                 "repeat": {"delay_ms": 300, "every_ms": 10,
                            "per_action": {"hotbar_next": {"every_ms": 400}, "close_inventory": {}, "nope": {}}}}
                """);
        assertEquals(Mode.REPEAT, t.mode(HOTBAR_NEXT));
        assertEquals(new Repeat(300, 400), t.repeat(HOTBAR_NEXT), "per action, delay inherited");
        assertEquals(new Repeat(300, Repeat.MIN_EVERY_MS), t.repeat(PLACE), "never faster than a tick");
        String w = String.join("\n", t.warnings());
        assertTrue(w.contains("inventory_click cannot be repeat"), w);
        assertTrue(w.contains("mine cannot be repeat"), w);
        assertTrue(w.contains("close_inventory cannot repeat"), w);
        assertTrue(w.contains("unknown action 'nope'"), w);
        assertEquals(Mode.TAP, t.mode(INVENTORY_CLICK));
    }

    @Test
    void untouchedOldDefaultsAreRecognised() throws Exception {
        String v1;
        try (var in = getClass().getResourceAsStream("/gesturecraft/default-rules-v1.json")) {
            v1 = new String(in.readAllBytes(), java.nio.charset.StandardCharsets.UTF_8);
        }
        // git may check this file out with either line ending (autocrlf on Windows), so build both.
        String lf = v1.replace("\r\n", "\n");
        String crlf = lf.replace("\n", "\r\n");
        assertTrue(RuleLoader.isUntouchedOldDefault(v1), "as checked out");
        assertTrue(RuleLoader.isUntouchedOldDefault(lf), "Unix line endings");
        assertTrue(RuleLoader.isUntouchedOldDefault(crlf), "Windows line endings");
        assertTrue(RuleLoader.isUntouchedOldDefault("\uFEFF" + crlf), "saved by an editor that adds a BOM");
        assertFalse(RuleLoader.isUntouchedOldDefault(v1.replace("\"attack\"", "\"jump\"")), "edited: keep it");
        assertFalse(RuleLoader.isUntouchedOldDefault(RuleLoader.defaultJson()));
        assertFalse(RuleLoader.isUntouchedOldDefault(null));
    }

    /** The adaptive mapping table from the project deck (slide 6). */
    @Test
    void defaultsMatchTheDeckTable() {
        RuleTable t = RuleLoader.defaults();
        // closed fist
        assertEquals(MINE, t.actionFor(LOOKING_AT_BLOCK, "fist"));
        assertEquals(ATTACK, t.actionFor(LOOKING_AT_MOB, "fist"));
        assertEquals(EAT, t.actionFor(FOOD_AND_HUNGRY, "fist"));
        assertEquals(INVENTORY_CLICK, t.actionFor(INVENTORY_OPEN, "fist"));
        assertEquals(SWIM_DOWN, t.actionFor(IN_WATER, "fist"));
        // point
        assertEquals(PLACE, t.actionFor(LOOKING_AT_BLOCK, "point"));
        assertEquals(NONE, t.actionFor(LOOKING_AT_MOB, "point"));
        assertEquals(NONE, t.actionFor(FOOD_AND_HUNGRY, "point"));
        assertEquals(MOVE_CURSOR, t.actionFor(INVENTORY_OPEN, "point"));
        assertEquals(NONE, t.actionFor(IN_WATER, "point"));
        // open palm
        assertEquals(JUMP, t.actionFor(LOOKING_AT_BLOCK, "open_palm"));
        assertEquals(SHIELD_OR_BACK_OFF, t.actionFor(LOOKING_AT_MOB, "open_palm"));
        assertEquals(JUMP, t.actionFor(FOOD_AND_HUNGRY, "open_palm"));
        assertEquals(CLOSE_INVENTORY, t.actionFor(INVENTORY_OPEN, "open_palm"));
        assertEquals(SWIM_UP, t.actionFor(IN_WATER, "open_palm"));
        // thumb swipe: next hotbar slot everywhere in the world (inherited from default)
        for (Context c : new Context[]{LOOKING_AT_BLOCK, LOOKING_AT_MOB, FOOD_AND_HUNGRY, IN_WATER, DEFAULT}) {
            assertEquals(HOTBAR_NEXT, t.actionFor(c, RuleTable.SWIPE_RIGHT), c.id());
            assertEquals(HOTBAR_PREV, t.actionFor(c, RuleTable.SWIPE_LEFT), c.id());
        }
        // menus do nothing
        assertEquals(NONE, t.actionFor(MENU, "fist"));
    }

    @Test
    void inventoryDoesNotInheritGameplayActions() {
        RuleTable t = RuleLoader.parse("{\"contexts\":{\"default\":{\"fist\":\"attack\",\"thumbs_up\":\"jump\"},\"inventory_open\":{}}}");
        assertEquals(NONE, t.actionFor(INVENTORY_OPEN, "fist"));
        assertEquals(JUMP, t.actionFor(LOOKING_AT_BLOCK, "thumbs_up"), "custom labels are fine");
    }

    @Test
    void badEntriesWarnButDoNotFail() {
        RuleTable t = RuleLoader.parse("""
                {"contexts": {
                   "default": {"fist": "explode", "point": "close_inventory", "open_palm": "jump"},
                   "underwater_cave": {"fist": "mine"},
                   "inventory_open": {"fist": "mine"}
                 },
                 "context_priority": ["inventory_open", "nonsense", "in_water"],
                 "modes": {"jump": "toggle", "mine": "sometimes", "walk_forward": "toggle"}}
                """);
        String w = String.join("\n", t.warnings());
        assertTrue(w.contains("unknown action 'explode'"), w);
        assertTrue(w.contains("'close_inventory' does not work in default"), w);
        assertTrue(w.contains("unknown context 'underwater_cave'"), w);
        assertTrue(w.contains("'mine' does not work in inventory_open"), w);
        assertTrue(w.contains("'inventory_open' is not a gameplay context"), w);
        assertTrue(w.contains("jump cannot be toggle"), w);
        assertTrue(w.contains("modes.mine"), w);
        assertEquals(JUMP, t.actionFor(DEFAULT, "open_palm"));
        assertEquals(NONE, t.actionFor(DEFAULT, "fist"));
        assertEquals(IN_WATER, t.priority().get(0), "user priority first, the rest after");
        assertEquals(Mode.TOGGLE, t.mode(WALK_FORWARD));
        assertEquals(Mode.TAP, t.mode(JUMP));
    }

    @Test
    void invalidJsonFallsBackToDefaults() {
        RuleTable t = RuleLoader.parse("{ this is not json");
        assertEquals(MINE, t.actionFor(LOOKING_AT_BLOCK, "fist"));
        assertTrue(t.warnings().get(0).contains("not valid JSON"));
    }

    @Test
    void swipeAliasAndDashes() {
        RuleTable t = RuleLoader.parse("{\"contexts\":{\"default\":{\"swipe\":\"hotbar_next\",\"point\":\"—\",\"fist\":\"Use-Hold\"}}}");
        assertEquals(HOTBAR_NEXT, t.actionFor(DEFAULT, "swipe_left"));
        assertEquals(HOTBAR_NEXT, t.actionFor(DEFAULT, "swipe_right"));
        assertEquals(NONE, t.actionFor(DEFAULT, "point"));
        assertEquals(USE_HOLD, t.actionFor(DEFAULT, "fist"));
    }

    @Test
    void lockCanBeDisabled() {
        assertNull(RuleLoader.parse("{\"lock\":{\"gesture\":\"none\"}}").lockGesture());
    }

    @Test
    void everyActionIdRoundTrips() {
        for (Action a : Action.values()) {
            assertEquals(a, Action.fromId(a.id()));
        }
        for (Context c : Context.values()) {
            assertEquals(c, Context.fromId(c.id()));
        }
    }
}
