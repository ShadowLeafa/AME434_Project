package gesturecraft.core.resolve;

import gesturecraft.core.protocol.HandState;
import gesturecraft.core.protocol.Roles;
import gesturecraft.core.protocol.VisionMessage;
import gesturecraft.core.resolve.ActionRecord.Phase;
import gesturecraft.core.rules.Action;
import gesturecraft.core.rules.Context;
import gesturecraft.core.rules.Key;
import gesturecraft.core.rules.Mode;
import gesturecraft.core.rules.Repeat;
import gesturecraft.core.rules.RuleTable;
import gesturecraft.core.state.GameState;

import java.util.ArrayList;
import java.util.Collection;
import java.util.EnumMap;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * The context resolver: recognized gesture + game state → Minecraft action.
 *
 * <p>Call {@link #tick} once per game tick with a fresh {@link GameState}, then feed it the vision
 * messages that arrived since the last tick ({@link #onEvent}, {@link #onFrame}). Actions go to
 * the {@link ActionSink}. Not thread-safe: use it from the game thread only.
 *
 * <p>Rules it enforces:
 * <ul>
 *   <li>A gesture's meaning is fixed when it starts. A held action (mining) keeps going until the
 *       gesture ends, even if the crosshair moves onto a mob.</li>
 *   <li>A {@code repeat} action (attack, place) fires once at the start and then keeps firing while
 *       the gesture is held. It only repeats while the latest frame still shows the gesture, and it
 *       stops if the crosshair moves onto a villager, player or pet that needs a confirm hold.</li>
 *   <li>Opening or closing a screen, pausing, losing the vision stream, or reloading the rules
 *       releases everything, toggles included.</li>
 *   <li>Risky actions (attacking a villager, player or pet; anything in {@code confirm_ms}) only
 *       fire once the gesture has been held for the confirm time.</li>
 *   <li>Holding the lock gesture ({@code open_palm}, 1 s) locks the current context; again unlocks.
 *       Not while that gesture is driving a held action (swim up, shield, eat): then the hold is
 *       the action, otherwise swimming up for a second would lock the player into {@code in_water}.</li>
 * </ul>
 */
public final class Resolver {

    /** A frame older than this no longer drives look / cursor movement. */
    public static final long STALE_FRAME_MS = 250;

    private RuleTable rules;
    private final ActionSink sink;
    private final ResolverListener listener;
    private final ContextTracker contexts;

    private boolean enabled = true;
    private long watchdogMs = 1000;
    private Set<String> lookFreeze = Set.of("fist", "point");

    private GameState state = GameState.notInGame();
    private final EnumMap<Key, Integer> keyRefs = new EnumMap<>(Key.class);
    /** Held / continuous action per hand side. */
    private final Map<String, Active> active = new LinkedHashMap<>();
    private final Map<Action, Active> toggled = new LinkedHashMap<>();
    /** Repeating action per hand side. */
    private final Map<String, Repeating> repeating = new LinkedHashMap<>();
    private final Map<String, Pending> pending = new LinkedHashMap<>();
    private final Map<String, HandState> hands = new HashMap<>();
    private final Set<String> lockFired = new HashSet<>();
    private boolean hasLook;
    private double lookX;
    private double lookY;
    private double lastFrameT = Double.NaN;
    private long lastFrameMs = Long.MIN_VALUE / 2;

    private record Active(String hand, String gesture, Action action, Mode mode, Context context, List<Key> keys) {
    }

    private record Pending(String hand, String gesture, Action action, Context context, int confirmMs, double t) {
    }

    private static final class Repeating {
        final String hand;
        final String gesture;
        final Action action;
        final Context context;
        final Repeat timing;
        /** Confirm hold the action already passed; a target needing more stops the repeat. */
        final int confirmedMs;
        long nextMs;
        int count = 1;

        Repeating(String hand, String gesture, Action action, Context context, Repeat timing, int confirmedMs,
                  long nextMs) {
            this.hand = hand;
            this.gesture = gesture;
            this.action = action;
            this.context = context;
            this.timing = timing;
            this.confirmedMs = confirmedMs;
            this.nextMs = nextMs;
        }
    }

    /**
     * Where the look or cursor input comes from this frame.
     *
     * @param active drive the camera / cursor with {@code x, y}
     * @param x      offset, +right
     * @param y      offset, +down
     * @param t      capture time of the vision frame it came from (Unix seconds), so filters can
     *               step once per camera frame; {@code NaN} when unknown
     * @param seen   the camera hand is in view, so {@code x, y} are valid even while looking is
     *               frozen (for the in-game look indicator)
     */
    public record Input(boolean active, double x, double y, double t, boolean seen) {
        static final Input NONE = new Input(false, 0, 0, Double.NaN, false);
    }

    public Resolver(RuleTable rules, ActionSink sink, ResolverListener listener) {
        this.rules = rules;
        this.sink = sink;
        this.listener = listener == null ? r -> { } : listener;
        this.contexts = new ContextTracker(rules.priority(), rules.contextStableMs());
    }

    // ------------------------------------------------------------ settings
    public void setWatchdogMs(long ms) {
        this.watchdogMs = ms;
    }

    /** Camera-hand gestures that pause looking around. */
    public void setLookFreezeGestures(Collection<String> gestures) {
        this.lookFreeze = Set.copyOf(gestures);
    }

    public void setRules(RuleTable rules) {
        releaseAll("rules reloaded");
        contexts.unlock();
        this.rules = rules;
        contexts.configure(rules.priority(), rules.contextStableMs());
    }

    public RuleTable rules() {
        return rules;
    }

    public boolean enabled() {
        return enabled;
    }

    /** Pause / resume gesture control. Pausing releases everything. */
    public void setEnabled(boolean on) {
        if (!on) {
            releaseAll("paused");
        }
        enabled = on;
    }

    // ------------------------------------------------------------ inputs
    /** Once per game tick, before this tick's vision messages. */
    public void tick(GameState s, long nowMs) {
        state = s;
        Context before = contexts.current();
        Context now = contexts.update(s, nowMs);
        if (before != now && (!before.isGameplay() || !now.isGameplay())) {
            releaseAll(now == Context.INVENTORY_OPEN ? "screen opened"
                    : now == Context.MENU ? "menu" : "screen closed");
        }
        if (nowMs - lastFrameMs > watchdogMs && anythingActive()) {
            releaseAll("no vision frames for " + watchdogMs + " ms");
        }
        if (enabled) {
            repeatDue(nowMs);
        }
    }

    /** The vision connection dropped. */
    public void visionLost() {
        releaseAll("vision disconnected");
        hands.clear();
        hasLook = false;
        lockFired.clear();
    }

    public void onMessage(VisionMessage m, long nowMs) {
        if (m instanceof VisionMessage.Event e) {
            onEvent(e, nowMs);
        } else if (m instanceof VisionMessage.Frame f) {
            onFrame(f, nowMs);
        }
    }

    public void onEvent(VisionMessage.Event ev, long nowMs) {
        if (!enabled || ev.kind() == null) {
            return;
        }
        switch (ev.kind()) {
            case VisionMessage.Event.START -> start(ev, nowMs);
            case VisionMessage.Event.END -> end(ev.hand(), ev.gesture());
            case VisionMessage.Event.SWIPE -> swipe(ev, nowMs);
            default -> {
            }
        }
    }

    public void onFrame(VisionMessage.Frame f, long nowMs) {
        lastFrameMs = nowMs;
        hands.clear();
        hands.putAll(f.hands());
        hasLook = f.hasLook();
        lookX = f.lookX();
        lookY = f.lookY();
        lastFrameT = f.t();
        if (!enabled) {
            return;
        }
        // confirm holds
        for (Pending p : new ArrayList<>(pending.values())) {
            HandState h = hands.get(p.hand());
            if (h == null || !h.gesture().equals(p.gesture())) {
                pending.remove(p.hand());
                emit(Phase.CONFIRM_CANCELLED, p.action(), p.context(), p.gesture(), p.hand(), -1, "gesture changed");
            } else if (h.heldMs() >= p.confirmMs()) {
                pending.remove(p.hand());
                fire(p.hand(), p.gesture(), p.action(), p.context(), p.confirmMs(), p.t(), nowMs, "confirmed");
            }
        }
        // stop palm: lock / unlock the context
        String lock = rules.lockGesture();
        if (lock != null) {
            for (HandState h : hands.values()) {
                if (h.isCamera()) {
                    continue;
                }
                if (lock.equals(h.gesture())) {
                    if (busyWith(h.side(), lock)) {
                        // The palm is doing a held action right now (swim up in water, shield
                        // facing a mob, eating): holding it is the action, not a lock request.
                        // Use up this hold so it cannot lock once the action stops either.
                        lockFired.add(h.side());
                    } else if (h.heldMs() >= rules.lockHoldMs() && lockFired.add(h.side())) {
                        toggleLock(h);
                    }
                } else {
                    lockFired.remove(h.side());
                }
            }
            lockFired.retainAll(hands.keySet());
        }
    }

    // ------------------------------------------------------------ outputs for the per-frame controllers
    /** Camera-hand offset to turn the view with, when there is a fresh one and no screen is open. */
    public Input lookInput(long nowMs) {
        return lookInput(nowMs, null, 0);
    }

    /**
     * Like {@link #lookInput(long)}, but reads the offset from {@code latest}, the newest frame the
     * network thread has received (see {@code VisionClient.latestFrame()}), instead of the last frame
     * handled on a game tick. Ticks run at 20 Hz while the camera runs at 30 Hz, so this takes up to
     * 50 ms of lag and stair-stepping out of looking around. Falls back to the tick's frame when
     * {@code latest} is null or stale.
     *
     * @param latestMs when {@code latest} arrived, same clock as {@code nowMs}
     */
    public Input lookInput(long nowMs, VisionMessage.Frame latest, long latestMs) {
        if (!enabled || !contexts.current().isGameplay()) {
            return Input.NONE;
        }
        boolean has;
        double x;
        double y;
        double t;
        HandState cam;
        if (latest != null && nowMs - latestMs <= STALE_FRAME_MS) {
            has = latest.hasLook();
            x = latest.lookX();
            y = latest.lookY();
            t = latest.t();
            cam = cameraHand(latest.hands());
        } else if (nowMs - lastFrameMs <= STALE_FRAME_MS) {
            has = hasLook;
            x = lookX;
            y = lookY;
            t = lastFrameT;
            cam = cameraHand(hands);
        } else {
            return Input.NONE;
        }
        if (!has) {
            return Input.NONE;
        }
        boolean frozen = cam != null && lookFreeze.contains(cam.gesture());
        return new Input(!frozen, x, y, t, true);
    }

    /** Offset to move the inventory cursor with: the camera hand, or a hand doing {@code move_cursor}. */
    public Input cursorInput(long nowMs) {
        if (!enabled || contexts.current() != Context.INVENTORY_OPEN || nowMs - lastFrameMs > STALE_FRAME_MS) {
            return Input.NONE;
        }
        Input best = Input.NONE;
        double bestMag = -1;
        if (hasLook) {
            best = new Input(true, lookX, lookY, lastFrameT, true);
            bestMag = Math.hypot(lookX, lookY);
        }
        for (Active a : active.values()) {
            if (a.action() != Action.MOVE_CURSOR) {
                continue;
            }
            HandState h = hands.get(a.hand());
            if (h != null && h.hasOffset() && Math.hypot(h.offsetX(), h.offsetY()) > bestMag) {
                best = new Input(true, h.offsetX(), h.offsetY(), lastFrameT, true);
                bestMag = Math.hypot(h.offsetX(), h.offsetY());
            }
        }
        return best;
    }

    // ------------------------------------------------------------ status
    public Context context() {
        return contexts.current();
    }

    public Context lockedContext() {
        return contexts.locked();
    }

    public GameState gameState() {
        return state;
    }

    /** Ids of actions currently held, continuous or toggled on. */
    public List<String> activeActions() {
        List<String> out = new ArrayList<>();
        for (Active a : active.values()) {
            out.add(a.action().id());
        }
        for (Active a : toggled.values()) {
            if (!out.contains(a.action().id())) {
                out.add(a.action().id());
            }
        }
        for (Repeating rp : repeating.values()) {
            if (!out.contains(rp.action.id())) {
                out.add(rp.action.id());
            }
        }
        return out;
    }

    /** How far the pending confirm hold is, 0..1, or -1 when nothing is waiting. */
    public double pendingProgress() {
        if (pending.isEmpty()) {
            return -1;
        }
        Pending p = pending.values().iterator().next();
        HandState h = hands.get(p.hand());
        if (h == null || !h.gesture().equals(p.gesture()) || p.confirmMs() <= 0) {
            return 0;
        }
        return Math.max(0, Math.min(1, h.heldMs() / p.confirmMs()));
    }

    /** The action waiting for a confirm hold, or {@code null}. */
    public String pendingConfirm() {
        return pending.isEmpty() ? null : pending.values().iterator().next().action().id();
    }

    /** What each gesture does right now (for the HUD and overlay). */
    public Map<String, Action> currentMapping() {
        return rules.mappingFor(contexts.current());
    }

    public boolean keyHeld(Key k) {
        return keyRefs.getOrDefault(k, 0) > 0;
    }

    // ------------------------------------------------------------ internals
    private void start(VisionMessage.Event ev, long nowMs) {
        String hand = ev.hand();
        end(hand, null); // vision sends end before start; be safe if one was lost
        Context ctx = contexts.current();
        boolean camera = Roles.CAMERA.equals(ev.role());
        Action a;
        if (camera) {
            if (!ctx.isGameplay()) {
                return;
            }
            a = rules.cameraAction(ev.gesture());
        } else {
            a = rules.actionFor(ctx, ev.gesture());
        }
        if (a == Action.NONE || !a.allowedIn(ctx)) {
            return;
        }
        int confirm = confirmFor(a);
        if (confirm > 0) {
            pending.put(hand, new Pending(hand, ev.gesture(), a, ctx, confirm, ev.t()));
            emit(Phase.CONFIRM_PENDING, a, ctx, ev.gesture(), hand, -1, "hold " + confirm + " ms to confirm");
            return;
        }
        fire(hand, ev.gesture(), a, ctx, 0, ev.t(), nowMs, null);
    }

    private void swipe(VisionMessage.Event ev, long nowMs) {
        String key = "swipe_" + ev.direction();
        Context ctx = contexts.current();
        Action a = Roles.CAMERA.equals(ev.role())
                ? (ctx.isGameplay() ? rules.cameraAction(key) : Action.NONE)
                : rules.actionFor(ctx, key);
        if (a == Action.NONE || !a.allowedIn(ctx)) {
            return;
        }
        Mode m = rules.mode(a);
        if (m == Mode.CONTINUOUS) {
            emit(Phase.BLOCKED, a, ctx, key, ev.hand(), -1, "a swipe cannot drive a continuous action");
            return;
        }
        if (confirmFor(a) > 0) {
            emit(Phase.BLOCKED, a, ctx, key, ev.hand(), -1, "needs a confirm hold; map it to a held gesture");
            return;
        }
        double latency = latency(ev.t(), nowMs);
        if (m == Mode.TOGGLE) {
            toggle(ev.hand(), key, a, ctx, latency);
        } else {
            // a swipe has no end, so a hold action becomes a tap
            doTap(a);
            emit(Phase.TAP, a, ctx, key, ev.hand(), latency, null);
        }
    }

    private void fire(String hand, String gesture, Action a, Context ctx, int confirmedMs, double t, long nowMs,
                      String detail) {
        double latency = latency(t, nowMs);
        switch (rules.mode(a)) {
            case TAP -> {
                doTap(a);
                emit(Phase.TAP, a, ctx, gesture, hand, latency, detail);
            }
            case REPEAT -> {
                doTap(a);
                Repeat timing = rules.repeat(a);
                repeating.put(hand, new Repeating(hand, gesture, a, ctx, timing, confirmedMs,
                        nowMs + timing.delayMs()));
                emit(Phase.START, a, ctx, gesture, hand, latency, detail);
            }
            case HOLD -> {
                List<Key> keys = keysFor(a);
                keys.forEach(this::press);
                active.put(hand, new Active(hand, gesture, a, Mode.HOLD, ctx, keys));
                emit(Phase.START, a, ctx, gesture, hand, latency, detail);
            }
            case TOGGLE -> toggle(hand, gesture, a, ctx, latency);
            case CONTINUOUS -> {
                active.put(hand, new Active(hand, gesture, a, Mode.CONTINUOUS, ctx, List.of()));
                emit(Phase.START, a, ctx, gesture, hand, latency, detail);
            }
        }
    }

    private void toggle(String hand, String gesture, Action a, Context ctx, double latency) {
        Active on = toggled.remove(a);
        if (on != null) {
            on.keys().forEach(this::release);
            emit(Phase.TOGGLE_OFF, a, ctx, gesture, hand, latency, null);
        } else {
            List<Key> keys = keysFor(a);
            keys.forEach(this::press);
            toggled.put(a, new Active(hand, gesture, a, Mode.TOGGLE, ctx, keys));
            emit(Phase.TOGGLE_ON, a, ctx, gesture, hand, latency, null);
        }
    }

    /** Ends what {@code hand} is doing (if {@code gesture} is null or matches). Toggles keep running. */
    private void end(String hand, String gesture) {
        Pending p = pending.get(hand);
        if (p != null && (gesture == null || p.gesture().equals(gesture))) {
            pending.remove(hand);
            emit(Phase.CONFIRM_CANCELLED, p.action(), p.context(), p.gesture(), hand, -1, "released too early");
        }
        Active a = active.get(hand);
        if (a != null && (gesture == null || a.gesture().equals(gesture))) {
            active.remove(hand);
            a.keys().forEach(this::release);
            emit(Phase.END, a.action(), a.context(), a.gesture(), hand, -1, null);
        }
        Repeating rp = repeating.get(hand);
        if (rp != null && (gesture == null || rp.gesture.equals(gesture))) {
            repeating.remove(hand);
            emit(Phase.END, rp.action, rp.context, rp.gesture, hand, -1, rp.count + "x");
        }
    }

    /** Fires the repeat actions whose time has come. */
    private void repeatDue(long nowMs) {
        if (repeating.isEmpty()) {
            return;
        }
        boolean fresh = nowMs - lastFrameMs <= STALE_FRAME_MS;
        for (Repeating rp : new ArrayList<>(repeating.values())) {
            if (nowMs < rp.nextMs) {
                continue;
            }
            HandState h = hands.get(rp.hand);
            if (!fresh || h == null || !rp.gesture.equals(h.gesture())) {
                // The hand is not (visibly) holding the gesture right now: wait, never fire blind.
                // The end event or the watchdog will stop it for good.
                continue;
            }
            if (confirmFor(rp.action) > rp.confirmedMs) {
                repeating.remove(rp.hand);
                emit(Phase.END, rp.action, rp.context, rp.gesture, rp.hand, -1,
                        "stopped: target needs a confirm hold");
                continue;
            }
            doTap(rp.action);
            rp.count++;
            // Catch up at most one step so a hiccup never fires a burst.
            rp.nextMs = Math.max(rp.nextMs + rp.timing.everyMs(), nowMs + rp.timing.everyMs() / 2);
            emit(Phase.REPEAT, rp.action, rp.context, rp.gesture, rp.hand, -1, Integer.toString(rp.count));
        }
    }

    private void releaseAll(String reason) {
        if (!anythingActive()) {
            return;
        }
        for (Active a : active.values()) {
            a.keys().forEach(this::release);
        }
        for (Active a : toggled.values()) {
            a.keys().forEach(this::release);
        }
        active.clear();
        toggled.clear();
        pending.clear();
        repeating.clear();
        for (Key k : new ArrayList<>(keyRefs.keySet())) {
            if (keyRefs.getOrDefault(k, 0) > 0) {
                sink.release(k);
            }
        }
        keyRefs.clear();
        emit(Phase.RELEASE_ALL, Action.NONE, contexts.current(), null, null, -1, reason);
    }

    private boolean anythingActive() {
        return !active.isEmpty() || !toggled.isEmpty() || !pending.isEmpty() || !repeating.isEmpty();
    }

    /** {@code hand} is holding {@code gesture} to keep an action going (held, repeating or confirming). */
    private boolean busyWith(String hand, String gesture) {
        Active a = active.get(hand);
        if (a != null && a.gesture().equals(gesture)) {
            return true;
        }
        Repeating rp = repeating.get(hand);
        if (rp != null && rp.gesture.equals(gesture)) {
            return true;
        }
        Pending p = pending.get(hand);
        return p != null && p.gesture().equals(gesture);
    }

    private void toggleLock(HandState h) {
        Context ctx = contexts.current();
        if (!ctx.isGameplay()) {
            return;
        }
        boolean locked = contexts.toggleLock();
        emit(locked ? Phase.LOCK : Phase.UNLOCK, Action.NONE, ctx, h.gesture(), h.side(), -1,
                locked ? "locked to " + ctx.id() : "unlocked");
    }

    private int confirmFor(Action a) {
        int ms = rules.confirmMs(a);
        boolean hitsEntity = a == Action.ATTACK || a == Action.MINE;
        if (hitsEntity && state.target() == GameState.Target.ENTITY
                && state.entity() == GameState.EntityKind.PROTECTED) {
            ms = Math.max(ms, rules.confirmProtectedMs());
        }
        return ms;
    }

    private List<Key> keysFor(Action a) {
        if (a == Action.SHIELD_OR_BACK_OFF) {
            return List.of(state.hasShield() ? Key.USE : Key.BACK);
        }
        return a.keys();
    }

    private void doTap(Action a) {
        switch (a) {
            case HOTBAR_NEXT -> sink.hotbar(1);
            case HOTBAR_PREV -> sink.hotbar(-1);
            case INVENTORY_CLICK -> sink.screenClick(0);
            case INVENTORY_RIGHT_CLICK -> sink.screenClick(1);
            case QUICK_MOVE -> sink.screenQuickMove();
            case CLOSE_INVENTORY -> sink.closeScreen();
            default -> {
                for (Key k : keysFor(a)) {
                    switch (k) {
                        case ATTACK, USE, INVENTORY, DROP -> sink.click(k);
                        default -> sink.tap(k);
                    }
                }
            }
        }
    }

    private void press(Key k) {
        if (keyRefs.merge(k, 1, Integer::sum) == 1) {
            sink.press(k);
        }
    }

    private void release(Key k) {
        int n = keyRefs.getOrDefault(k, 0);
        if (n <= 1) {
            keyRefs.remove(k);
            if (n == 1) {
                sink.release(k);
            }
        } else {
            keyRefs.put(k, n - 1);
        }
    }

    private static HandState cameraHand(Map<String, HandState> hands) {
        for (HandState h : hands.values()) {
            if (h.isCamera()) {
                return h;
            }
        }
        return null;
    }

    private static double latency(double t, long nowMs) {
        return t > 0 ? Math.max(0, nowMs - t * 1000.0) : -1;
    }

    private void emit(Phase phase, Action a, Context ctx, String gesture, String hand, double latency, String detail) {
        listener.onAction(new ActionRecord(phase, a, ctx, gesture, hand, latency, detail));
    }
}
