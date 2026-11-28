package gesturecraft.core.state;

/**
 * A snapshot of what the resolver needs to know about the game, read by the mod every tick.
 * Kept free of Minecraft classes so the resolver can be tested without the game.
 *
 * @param inGame      a world is loaded and the player exists
 * @param screen      which kind of screen is open
 * @param target      what the crosshair is on
 * @param entity      kind of entity under the crosshair (when {@code target == ENTITY})
 * @param holdingFood the main-hand item is edible
 * @param canEat      holding food and the player can eat it now (hungry, or always-edible food)
 * @param hasShield   a shield is in either hand
 * @param inWater     the player is touching water
 * @param heldItem    item id, for display only (e.g. {@code minecraft:bread})
 * @param targetId    block or entity id under the crosshair, for display only
 * @param foodLevel   hunger bar, 0..20
 */
public record GameState(boolean inGame, Screen screen, Target target, EntityKind entity, boolean holdingFood,
                        boolean canEat, boolean hasShield, boolean inWater, String heldItem, String targetId,
                        int foodLevel) {

    public enum Screen { NONE, INVENTORY, OTHER }

    public enum Target { NONE, BLOCK, ENTITY }

    public enum EntityKind {
        /** Hostile mob. */
        HOSTILE,
        /** Animal or other living entity. */
        PASSIVE,
        /** Villagers, traders, players, tamed pets, player-built iron golems: attacking them needs a confirm hold. */
        PROTECTED,
        /** Not alive: boats, item frames, minecarts... */
        OTHER
    }

    public static GameState notInGame() {
        return new GameState(false, Screen.NONE, Target.NONE, null, false, false, false, false, null, null, 20);
    }

    /** Plain in-game state, looking at nothing. Use the {@code with*} methods to change it. */
    public static GameState idle() {
        return new GameState(true, Screen.NONE, Target.NONE, null, false, false, false, false, "minecraft:air",
                null, 20);
    }

    public GameState withScreen(Screen s) {
        return new GameState(inGame, s, target, entity, holdingFood, canEat, hasShield, inWater, heldItem, targetId,
                foodLevel);
    }

    public GameState lookingAtBlock(String id) {
        return new GameState(inGame, screen, Target.BLOCK, null, holdingFood, canEat, hasShield, inWater, heldItem,
                id, foodLevel);
    }

    public GameState lookingAtEntity(EntityKind kind, String id) {
        return new GameState(inGame, screen, Target.ENTITY, kind, holdingFood, canEat, hasShield, inWater, heldItem,
                id, foodLevel);
    }

    public GameState lookingAtNothing() {
        return new GameState(inGame, screen, Target.NONE, null, holdingFood, canEat, hasShield, inWater, heldItem,
                null, foodLevel);
    }

    public GameState holdingFood(boolean hungry) {
        return new GameState(inGame, screen, target, entity, true, hungry, hasShield, inWater, "minecraft:bread",
                targetId, hungry ? 12 : 20);
    }

    public GameState withShield(boolean shield) {
        return new GameState(inGame, screen, target, entity, holdingFood, canEat, shield, inWater, heldItem, targetId,
                foodLevel);
    }

    public GameState inWater(boolean water) {
        return new GameState(inGame, screen, target, entity, holdingFood, canEat, hasShield, water, heldItem,
                targetId, foodLevel);
    }
}
