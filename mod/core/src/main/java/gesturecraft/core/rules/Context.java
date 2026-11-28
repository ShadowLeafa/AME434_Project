package gesturecraft.core.rules;

import java.util.Locale;

/** The game situations a gesture can mean something different in (deck slide 6). */
public enum Context {
    DEFAULT(true),
    LOOKING_AT_BLOCK(true),
    LOOKING_AT_MOB(true),
    FOOD_AND_HUNGRY(true),
    IN_WATER(true),
    INVENTORY_OPEN(false),
    /** Chat, pause menu, death screen, title screen: gestures do nothing. */
    MENU(false);

    private final boolean gameplay;

    Context(boolean gameplay) {
        this.gameplay = gameplay;
    }

    /** True for contexts where the player is moving around in the world (no screen open). */
    public boolean isGameplay() {
        return gameplay;
    }

    public String id() {
        return name().toLowerCase(Locale.ROOT);
    }

    public static Context fromId(String id) {
        for (Context c : values()) {
            if (c.id().equals(id)) {
                return c;
            }
        }
        return null;
    }
}
