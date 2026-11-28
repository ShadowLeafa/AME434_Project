package gesturecraft.core.resolve;

import gesturecraft.core.rules.Context;
import gesturecraft.core.state.GameState;

import java.util.List;

/** Picks the context for a game state: screens first, then the first gameplay context that applies. */
public final class ContextDetector {

    private ContextDetector() {
    }

    public static Context detect(GameState s, List<Context> priority) {
        if (!s.inGame()) {
            return Context.MENU;
        }
        switch (s.screen()) {
            case INVENTORY:
                return Context.INVENTORY_OPEN;
            case OTHER:
                return Context.MENU;
            default:
                break;
        }
        for (Context c : priority) {
            if (applies(c, s)) {
                return c;
            }
        }
        return Context.DEFAULT;
    }

    public static boolean applies(Context c, GameState s) {
        return switch (c) {
            case LOOKING_AT_MOB -> s.target() == GameState.Target.ENTITY;
            case FOOD_AND_HUNGRY -> s.holdingFood() && s.canEat();
            case LOOKING_AT_BLOCK -> s.target() == GameState.Target.BLOCK;
            case IN_WATER -> s.inWater();
            case DEFAULT -> true;
            case INVENTORY_OPEN -> s.screen() == GameState.Screen.INVENTORY;
            case MENU -> s.screen() == GameState.Screen.OTHER || !s.inGame();
        };
    }
}
