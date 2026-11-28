package gesturecraft.mc;

import gesturecraft.core.resolve.ActionSink;
import gesturecraft.core.resolve.Resolver;
import gesturecraft.core.rules.Key;
import gesturecraft.mc.mixin.HandledScreenAccessor;
import gesturecraft.mc.mixin.MouseInvoker;
import net.fabricmc.fabric.api.client.keybinding.v1.KeyBindingHelper;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.gui.screen.Screen;
import net.minecraft.client.gui.screen.ingame.HandledScreen;
import net.minecraft.client.option.GameOptions;
import net.minecraft.client.option.KeyBinding;
import net.minecraft.client.option.StickyKeyBinding;
import net.minecraft.client.util.Window;
import net.minecraft.screen.slot.Slot;
import net.minecraft.screen.slot.SlotActionType;
import org.lwjgl.glfw.GLFW;

import java.util.EnumMap;
import java.util.EnumSet;
import java.util.Iterator;
import java.util.Map;
import java.util.Set;

/**
 * Performs resolved actions inside Minecraft by driving the player's own key bindings (so it
 * respects their key setup) and Minecraft's mouse handler. No OS-level input injection, so it
 * cannot type into other windows by accident.
 */
final class MinecraftActions implements ActionSink {

    private final int tapTicks;
    private final Set<Key> held = EnumSet.noneOf(Key.class);
    private final Map<Key, Integer> pulses = new EnumMap<>(Key.class);
    private boolean warnedQuickMove;
    private boolean warnedMouse;
    /** Own cursor position (GUI units), used only if the mouse invoker mixin is unavailable. */
    private double cursorX = -1;
    private double cursorY = -1;

    MinecraftActions(int tapTicks) {
        this.tapTicks = Math.max(1, tapTicks);
    }

    private static MinecraftClient mc() {
        return MinecraftClient.getInstance();
    }

    private static KeyBinding binding(Key k) {
        GameOptions o = mc().options;
        return switch (k) {
            case ATTACK -> o.attackKey;
            case USE -> o.useKey;
            case JUMP -> o.jumpKey;
            case SNEAK -> o.sneakKey;
            case SPRINT -> o.sprintKey;
            case FORWARD -> o.forwardKey;
            case BACK -> o.backKey;
            case LEFT -> o.leftKey;
            case RIGHT -> o.rightKey;
            case INVENTORY -> o.inventoryKey;
            case DROP -> o.dropKey;
        };
    }

    private static void pressEvent(KeyBinding kb) {
        KeyBinding.onKeyPressed(KeyBindingHelper.getBoundKeyOf(kb));
    }

    // ------------------------------------------------------------ ActionSink
    @Override
    public void press(Key key) {
        KeyBinding kb = binding(key);
        held.add(key);
        pulses.remove(key);
        kb.setPressed(true);
        pressEvent(kb);
    }

    @Override
    public void release(Key key) {
        held.remove(key);
        binding(key).setPressed(false);
    }

    @Override
    public void click(Key key) {
        pressEvent(binding(key));
    }

    @Override
    public void tap(Key key) {
        KeyBinding kb = binding(key);
        kb.setPressed(true);
        pressEvent(kb);
        if (!held.contains(key)) {
            pulses.put(key, tapTicks);
        }
    }

    @Override
    public void hotbar(int delta) {
        MinecraftClient c = mc();
        if (c.player == null) {
            return;
        }
        // Same as the scroll wheel: the interaction manager syncs the slot to the server each tick.
        var inv = c.player.getInventory();
        inv.selectedSlot = Math.floorMod(inv.selectedSlot + delta, 9);
    }

    @Override
    public void screenClick(int button) {
        MinecraftClient c = mc();
        Screen screen = c.currentScreen;
        if (screen == null) {
            return;
        }
        long handle = c.getWindow().getHandle();
        try {
            MouseInvoker m = (MouseInvoker) c.mouse;
            m.gesturecraft$onMouseButton(handle, button, GLFW.GLFW_PRESS, 0);
            m.gesturecraft$onMouseButton(handle, button, GLFW.GLFW_RELEASE, 0);
        } catch (ClassCastException | LinkageError e) {
            warnMouse(e);
            double[] gui = cursorGui(c);
            screen.mouseClicked(gui[0], gui[1], button);
            screen.mouseReleased(gui[0], gui[1], button);
        }
    }

    @Override
    public void screenQuickMove() {
        MinecraftClient c = mc();
        if (!(c.currentScreen instanceof HandledScreen<?> hs) || c.player == null || c.interactionManager == null) {
            return;
        }
        Slot slot;
        try {
            slot = ((HandledScreenAccessor) hs).gesturecraft$getFocusedSlot();
        } catch (ClassCastException | LinkageError e) {
            if (!warnedQuickMove) {
                warnedQuickMove = true;
                GestureCraftClient.LOG.warn("Quick move unavailable (screen accessor mixin not applied): {}", e.toString());
            }
            return;
        }
        if (slot != null) {
            c.interactionManager.clickSlot(hs.getScreenHandler().syncId, slot.id, 0, SlotActionType.QUICK_MOVE, c.player);
        }
    }

    @Override
    public void closeScreen() {
        Screen s = mc().currentScreen;
        if (s != null) {
            s.close();
        }
    }

    // ------------------------------------------------------------ per tick / per frame
    /** Start of every client tick: end key taps, keep held keys down. */
    void tick(Resolver resolver) {
        for (Iterator<Map.Entry<Key, Integer>> it = pulses.entrySet().iterator(); it.hasNext(); ) {
            Map.Entry<Key, Integer> e = it.next();
            int left = e.getValue() - 1;
            if (left <= 0) {
                it.remove();
                if (!held.contains(e.getKey())) {
                    binding(e.getKey()).setPressed(false);
                }
            } else {
                e.setValue(left);
            }
        }
        // Minecraft un-presses keys on some window events; keep ours down while playing.
        if (mc().currentScreen == null) {
            for (Key k : held) {
                KeyBinding kb = binding(k);
                if (!kb.isPressed() && !(kb instanceof StickyKeyBinding)) {
                    kb.setPressed(true);
                }
            }
        }
    }

    /** Releases every key this class pressed (mod shutting down / paused). */
    void releaseAll() {
        for (Key k : held) {
            binding(k).setPressed(false);
        }
        held.clear();
        for (Key k : pulses.keySet()) {
            binding(k).setPressed(false);
        }
        pulses.clear();
    }

    /** Moves the cursor in an open screen by (dx, dy) GUI pixels. */
    void moveCursor(double dx, double dy) {
        if (dx == 0 && dy == 0) {
            return;
        }
        MinecraftClient c = mc();
        Window w = c.getWindow();
        double sx = (double) w.getWidth() / Math.max(1, w.getScaledWidth());
        double sy = (double) w.getHeight() / Math.max(1, w.getScaledHeight());
        double[] gui = cursorGui(c);
        double gx = clamp(gui[0] + dx, 0, w.getScaledWidth() - 1);
        double gy = clamp(gui[1] + dy, 0, w.getScaledHeight() - 1);
        cursorX = gx;
        cursorY = gy;
        double wx = gx * sx;
        double wy = gy * sy;
        GLFW.glfwSetCursorPos(w.getHandle(), wx, wy);
        try {
            ((MouseInvoker) c.mouse).gesturecraft$onCursorPos(w.getHandle(), wx, wy);
        } catch (ClassCastException | LinkageError e) {
            warnMouse(e);
        }
    }

    /** Screen opened: start the virtual cursor wherever the real one is. */
    void resetCursor() {
        cursorX = -1;
        cursorY = -1;
    }

    private double[] cursorGui(MinecraftClient c) {
        Window w = c.getWindow();
        double mx = c.mouse.getX() * w.getScaledWidth() / Math.max(1, w.getWidth());
        double my = c.mouse.getY() * w.getScaledHeight() / Math.max(1, w.getHeight());
        if (!warnedMouse || cursorX < 0) {
            return new double[]{mx, my};
        }
        return new double[]{cursorX, cursorY};
    }

    private void warnMouse(Throwable e) {
        if (!warnedMouse) {
            warnedMouse = true;
            GestureCraftClient.LOG.warn("Virtual mouse falling back to direct screen calls: {}", e.toString());
        }
    }

    private static double clamp(double v, double lo, double hi) {
        return Math.max(lo, Math.min(hi, v));
    }
}
