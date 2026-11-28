package gesturecraft.mc.mixin;

import net.minecraft.client.Mouse;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Invoker;

/**
 * Feeds virtual mouse movement and clicks through Minecraft's own mouse handler, so screens see
 * them exactly like a real mouse (hover highlight, clicks, drags).
 */
@Mixin(Mouse.class)
public interface MouseInvoker {

    @Invoker("onCursorPos")
    void gesturecraft$onCursorPos(long window, double x, double y);

    @Invoker("onMouseButton")
    void gesturecraft$onMouseButton(long window, int button, int action, int mods);
}
