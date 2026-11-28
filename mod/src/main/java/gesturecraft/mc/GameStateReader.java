package gesturecraft.mc;

import gesturecraft.core.state.GameState;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.gui.screen.Screen;
import net.minecraft.client.gui.screen.ingame.HandledScreen;
import net.minecraft.client.network.ClientPlayerEntity;
import net.minecraft.component.DataComponentTypes;
import net.minecraft.component.type.FoodComponent;
import net.minecraft.entity.Entity;
import net.minecraft.entity.EntityType;
import net.minecraft.entity.LivingEntity;
import net.minecraft.entity.decoration.ArmorStandEntity;
import net.minecraft.entity.mob.Monster;
import net.minecraft.entity.passive.IronGolemEntity;
import net.minecraft.entity.passive.MerchantEntity;
import net.minecraft.entity.passive.TameableEntity;
import net.minecraft.entity.player.PlayerEntity;
import net.minecraft.item.ItemStack;
import net.minecraft.item.ShieldItem;
import net.minecraft.registry.Registries;
import net.minecraft.util.hit.BlockHitResult;
import net.minecraft.util.hit.EntityHitResult;
import net.minecraft.util.hit.HitResult;

/** Reads the game state the resolver needs: crosshair target, open screen, held item, hunger, water. */
final class GameStateReader {

    private GameStateReader() {
    }

    static GameState read(MinecraftClient client) {
        ClientPlayerEntity p = client.player;
        if (p == null || client.world == null) {
            return GameState.notInGame();
        }
        Screen screen = client.currentScreen;
        GameState.Screen sk = screen == null ? GameState.Screen.NONE
                : screen instanceof HandledScreen<?> ? GameState.Screen.INVENTORY : GameState.Screen.OTHER;

        GameState.Target target = GameState.Target.NONE;
        GameState.EntityKind kind = null;
        String targetId = null;
        HitResult hit = client.crosshairTarget;
        if (hit != null && hit.getType() == HitResult.Type.BLOCK && hit instanceof BlockHitResult bhr) {
            target = GameState.Target.BLOCK;
            targetId = Registries.BLOCK.getId(client.world.getBlockState(bhr.getBlockPos()).getBlock()).toString();
        } else if (hit != null && hit.getType() == HitResult.Type.ENTITY && hit instanceof EntityHitResult ehr) {
            Entity e = ehr.getEntity();
            target = GameState.Target.ENTITY;
            kind = classify(e);
            targetId = EntityType.getId(e.getType()).toString();
        }

        ItemStack main = p.getMainHandStack();
        FoodComponent food = main.get(DataComponentTypes.FOOD);
        boolean holdingFood = food != null;
        boolean canEat = holdingFood && p.canConsume(food.canAlwaysEat());
        boolean shield = main.getItem() instanceof ShieldItem || p.getOffHandStack().getItem() instanceof ShieldItem;
        String held = Registries.ITEM.getId(main.getItem()).toString();
        return new GameState(true, sk, target, kind, holdingFood, canEat, shield, p.isTouchingWater(), held,
                targetId, p.getHungerManager().getFoodLevel());
    }

    static GameState.EntityKind classify(Entity e) {
        if (e instanceof MerchantEntity || e instanceof PlayerEntity) {
            return GameState.EntityKind.PROTECTED;
        }
        if (e instanceof TameableEntity t && t.isTamed()) {
            return GameState.EntityKind.PROTECTED;
        }
        if (e instanceof IronGolemEntity g && g.isPlayerCreated()) {
            return GameState.EntityKind.PROTECTED;
        }
        if (e instanceof Monster) {
            return GameState.EntityKind.HOSTILE;
        }
        if (e instanceof LivingEntity && !(e instanceof ArmorStandEntity)) {
            return GameState.EntityKind.PASSIVE;
        }
        return GameState.EntityKind.OTHER;
    }
}
