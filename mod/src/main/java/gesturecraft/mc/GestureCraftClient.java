package gesturecraft.mc;

import gesturecraft.core.config.Settings;
import gesturecraft.core.look.CursorController;
import gesturecraft.core.look.LookController;
import gesturecraft.core.net.StatusPublisher;
import gesturecraft.core.net.StatusServer;
import gesturecraft.core.net.VisionClient;
import gesturecraft.core.protocol.Roles;
import gesturecraft.core.protocol.VisionMessage;
import gesturecraft.core.resolve.ActionRecord;
import gesturecraft.core.resolve.Resolver;
import gesturecraft.core.rules.RuleTable;
import gesturecraft.core.state.GameState;
import net.fabricmc.api.ClientModInitializer;
import net.fabricmc.fabric.api.client.event.lifecycle.v1.ClientLifecycleEvents;
import net.fabricmc.fabric.api.client.event.lifecycle.v1.ClientTickEvents;
import net.fabricmc.fabric.api.client.keybinding.v1.KeyBindingHelper;
import net.fabricmc.fabric.api.client.rendering.v1.HudRenderCallback;
import net.fabricmc.fabric.api.client.rendering.v1.WorldRenderEvents;
import net.fabricmc.fabric.api.client.screen.v1.ScreenEvents;
import net.fabricmc.loader.api.FabricLoader;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.gui.screen.ingame.HandledScreen;
import net.minecraft.client.option.KeyBinding;
import net.minecraft.client.util.InputUtil;
import net.minecraft.text.Text;
import org.lwjgl.glfw.GLFW;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.io.IOException;

/**
 * GestureCraft client mod. Each tick: read the game state, feed the vision stream through the
 * context resolver, and perform the resulting actions. Each frame: turn the camera (or move the
 * inventory cursor) from the camera hand's offset.
 */
public final class GestureCraftClient implements ClientModInitializer {

    public static final String MOD_ID = "gesturecraft";
    public static final Logger LOG = LoggerFactory.getLogger("GestureCraft");
    /** Entity.changeLookDirection multiplies by this; we pass degrees. */
    private static final double DEGREES_PER_MOUSE_UNIT = 0.15;

    private ConfigFiles config;
    private Settings settings;
    private Resolver resolver;
    private MinecraftActions actions;
    private VisionClient vision;
    private StatusServer statusServer;
    private StatusPublisher status;
    private LookController look;
    private CursorController cursor;
    private GestureHud hud;
    private KeyBinding toggleKey;
    private KeyBinding reloadKey;
    private int seenDisconnects;
    private long lastLookNanos;
    private long lastCursorNanos;
    private boolean pauseSettingApplied;
    /** Vision connection state last tick, to tell the player when it changes. */
    private boolean visionWasConnected;

    @Override
    public void onInitializeClient() {
        config = new ConfigFiles(FabricLoader.getInstance().getConfigDir().resolve(MOD_ID));
        settings = config.loadSettings();
        RuleTable rules = config.loadRules();

        actions = new MinecraftActions(settings.tap_ticks);
        hud = new GestureHud(settings.hud.enabled);
        hud.setWarnings(rules.warnings().size());
        resolver = new Resolver(rules, actions, this::onAction);
        applySettings();

        vision = new VisionClient(settings.vision.host, settings.vision.port, LOG::info);
        vision.start();
        if (settings.status.enabled) {
            try {
                statusServer = new StatusServer(settings.status.host, settings.status.port);
                statusServer.setHello(StatusPublisher::hello);
                status = new StatusPublisher(statusServer::broadcast);
                LOG.info("Status stream on tcp://{}:{}", settings.status.host, statusServer.port());
            } catch (IOException e) {
                LOG.warn("Status stream disabled, port {} unavailable: {}", settings.status.port, e.toString());
            }
        }

        toggleKey = KeyBindingHelper.registerKeyBinding(new KeyBinding("key.gesturecraft.toggle",
                InputUtil.Type.KEYSYM, GLFW.GLFW_KEY_F8, "key.categories.gesturecraft"));
        reloadKey = KeyBindingHelper.registerKeyBinding(new KeyBinding("key.gesturecraft.reload",
                InputUtil.Type.KEYSYM, GLFW.GLFW_KEY_F9, "key.categories.gesturecraft"));

        ClientTickEvents.START_CLIENT_TICK.register(this::onTick);
        WorldRenderEvents.START.register(context -> onWorldFrame());
        ScreenEvents.AFTER_INIT.register((client, screen, w, h) -> {
            if (screen instanceof HandledScreen<?>) {
                actions.resetCursor();
                lastCursorNanos = 0;
                ScreenEvents.beforeRender(screen).register((s, dc, mx, my, delta) -> onScreenFrame());
            }
        });
        HudRenderCallback.EVENT.register((dc, tickCounter) -> hud.render(dc, resolver, vision.connected(),
                hasCameraHand()));
        ClientLifecycleEvents.CLIENT_STOPPING.register(client -> shutdown());
        LOG.info("GestureCraft ready; waiting for vision on {}", vision.address());
    }

    private void applySettings() {
        resolver.setWatchdogMs(settings.watchdog_ms);
        resolver.setLookFreezeGestures(settings.look.freeze_gestures);
        look = new LookController(settings.look);
        cursor = new CursorController(settings.cursor);
        hud.setEnabled(settings.hud.enabled);
        hud.setLookIndicator(settings.hud.look_indicator, settings.look.dead_zone, settings.look.full_speed_at);
    }

    // ------------------------------------------------------------ every tick
    private void onTick(MinecraftClient client) {
        while (toggleKey.wasPressed()) {
            resolver.setEnabled(!resolver.enabled());
            actionBar(client, resolver.enabled() ? "Gesture control on" : "Gesture control paused (F8 to resume)");
        }
        while (reloadKey.wasPressed()) {
            reload(client);
        }
        if (settings.disable_pause_on_lost_focus && !pauseSettingApplied && client.options != null) {
            client.options.pauseOnLostFocus = false;
            pauseSettingApplied = true;
        }

        long now = System.currentTimeMillis();
        if (vision.disconnects() != seenDisconnects) {
            seenDisconnects = vision.disconnects();
            resolver.visionLost();
        }
        boolean connected = vision.connected();
        if (connected != visionWasConnected) {
            visionWasConnected = connected;
            actionBar(client, connected ? "GestureCraft: vision connected"
                    : "GestureCraft: vision disconnected, all gesture keys released");
        }
        GameState state = GameStateReader.read(client);
        resolver.tick(state, now);
        for (VisionMessage m : vision.drain()) {
            resolver.onMessage(m, now);
        }
        actions.tick(resolver);
        if (status != null) {
            status.maybeSendStatus(resolver, vision.connected(), now);
        }
    }

    // ------------------------------------------------------------ every frame
    private void onWorldFrame() {
        MinecraftClient c = MinecraftClient.getInstance();
        long t = System.nanoTime();
        double dt = lastLookNanos == 0 ? 0 : (t - lastLookNanos) / 1e9;
        lastLookNanos = t;
        if (c.player == null || c.currentScreen != null) {
            look.update(false, 0, 0, dt);
            hud.setLook(false, 0, 0, false, false);
            return;
        }
        // Read the newest camera frame straight from the network thread, not the one the last
        // 20 Hz game tick handled: looking around reacts up to 50 ms sooner and moves without steps.
        VisionClient.Latest latest = vision.latestFrame();
        Resolver.Input in = latest == null
                ? resolver.lookInput(System.currentTimeMillis())
                : resolver.lookInput(System.currentTimeMillis(), latest.frame(), latest.receivedMs());
        double[] d = look.update(in.active(), in.x(), in.y(), in.t(), dt);
        hud.setLook(in.seen(), in.x(), in.y(), in.active(), look.turning());
        if (d[0] != 0 || d[1] != 0) {
            c.player.changeLookDirection(d[0] / DEGREES_PER_MOUSE_UNIT, d[1] / DEGREES_PER_MOUSE_UNIT);
        }
    }

    private void onScreenFrame() {
        long t = System.nanoTime();
        double dt = lastCursorNanos == 0 ? 0 : (t - lastCursorNanos) / 1e9;
        lastCursorNanos = t;
        Resolver.Input in = resolver.cursorInput(System.currentTimeMillis());
        double[] d = cursor.update(in.active(), in.x(), in.y(), dt);
        actions.moveCursor(d[0], d[1]);
    }

    /** Whether the vision process gave one hand the camera (look) role. */
    private boolean hasCameraHand() {
        VisionMessage.Hello h = vision.hello();
        return h != null && h.roles() != null && h.roles().containsValue(Roles.CAMERA);
    }

    // ------------------------------------------------------------ events
    private void onAction(ActionRecord r) {
        hud.onAction(r);
        if (status != null) {
            status.sendAction(r, System.currentTimeMillis());
        }
        MinecraftClient c = MinecraftClient.getInstance();
        switch (r.phase()) {
            case CONFIRM_PENDING -> actionBar(c, "Keep holding to " + r.action().id().replace('_', ' '));
            case TOGGLE_ON -> actionBar(c, GestureHud.pretty(r.action()) + " on: make the same gesture again to stop");
            case TOGGLE_OFF -> actionBar(c, GestureHud.pretty(r.action()) + " off");
            case END -> {
                if (r.detail() != null && r.detail().startsWith("stopped")) {
                    actionBar(c, GestureHud.pretty(r.action()) + " " + r.detail());
                }
            }
            case LOCK -> actionBar(c, "Locked: " + GestureHud.pretty(r.context()) + " (hold palm again to unlock)");
            case UNLOCK -> actionBar(c, "Context unlocked");
            case RELEASE_ALL -> {
                LOG.debug("Released all: {}", r.detail());
                // Tell the player why their mining / walking just stopped, unless it was their own doing
                // (opening a screen, F8) or the vision-connected message above already says so.
                if (r.detail() != null && r.detail().startsWith("no vision frames")) {
                    actionBar(c, "GestureCraft: hand tracking stalled, all gesture keys released");
                }
            }
            default -> {
            }
        }
        if (r.latencyMs() >= 0 && LOG.isDebugEnabled()) {
            LOG.debug("{} {} in {} ({} ms)", r.phase(), r.action().id(), r.context().id(), Math.round(r.latencyMs()));
        }
    }

    private void reload(MinecraftClient client) {
        Settings old = settings;
        settings = config.loadSettings();
        RuleTable rules = config.loadRules();
        resolver.setRules(rules);
        hud.setWarnings(rules.warnings().size());
        applySettings();
        if (!settings.vision.host.equals(old.vision.host) || settings.vision.port != old.vision.port) {
            vision.close();
            vision = new VisionClient(settings.vision.host, settings.vision.port, LOG::info);
            vision.start();
            seenDisconnects = 0;
        }
        int n = rules.warnings().size();
        actionBar(client, "GestureCraft rules reloaded" + (n == 0 ? "" : " (" + n + " warnings, see log)"));
    }

    private static void actionBar(MinecraftClient c, String text) {
        if (c.player != null) {
            c.player.sendMessage(Text.literal(text), true);
        }
    }

    private void shutdown() {
        resolver.visionLost();
        actions.releaseAll();
        vision.close();
        if (statusServer != null) {
            statusServer.close();
        }
    }
}
