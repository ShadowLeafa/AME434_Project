package gesturecraft.core;

import gesturecraft.core.protocol.VisionMessage;
import gesturecraft.core.resolve.ActionRecord;
import gesturecraft.core.resolve.ActionRecord.Phase;
import gesturecraft.core.resolve.Resolver;
import gesturecraft.core.rules.Context;
import gesturecraft.core.rules.Key;
import gesturecraft.core.rules.RuleLoader;
import gesturecraft.core.rules.RuleTable;
import gesturecraft.core.state.GameState;
import gesturecraft.core.state.GameState.EntityKind;
import gesturecraft.core.state.GameState.Screen;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.util.ArrayList;
import java.util.List;

import static gesturecraft.core.Msg.*;
import static org.junit.jupiter.api.Assertions.*;

class ResolverTest {

    static final GameState BLOCK = GameState.idle().lookingAtBlock("minecraft:stone");
    static final GameState ZOMBIE = GameState.idle().lookingAtEntity(EntityKind.HOSTILE, "minecraft:zombie");
    static final GameState VILLAGER = GameState.idle().lookingAtEntity(EntityKind.PROTECTED, "minecraft:villager");
    static final GameState INVENTORY = GameState.idle().withScreen(Screen.INVENTORY);

    RecordingSink sink;
    List<ActionRecord> records;
    Resolver r;
    long now;

    @BeforeEach
    void setUp() {
        sink = new RecordingSink();
        records = new ArrayList<>();
        r = new Resolver(RuleLoader.defaults(), sink, records::add);
        now = 1_000_000;
    }

    /** One game tick at +50 ms with state {@code s}, plus a frame so the watchdog stays quiet. */
    void tick(GameState s) {
        now += 50;
        r.tick(s, now);
        r.onFrame(frame("neutral", 0), now);
    }

    /** Ticks for {@code ms} while the gesture hand keeps showing {@code gesture}; returns the sink calls. */
    List<String> holdFor(GameState s, String gesture, long ms) {
        long until = now + ms;
        while (now < until) {
            now += 50;
            r.tick(s, now);
            r.onFrame(frame(gesture, 0), now);
        }
        return sink.take();
    }

    /** Ticks until a new context is stable (default 150 ms). */
    void settle(GameState s) {
        for (int i = 0; i < 5; i++) {
            tick(s);
        }
    }

    @Test
    void sameFistMeansDifferentThingsByContext() {
        settle(BLOCK);
        assertEquals(Context.LOOKING_AT_BLOCK, r.context());
        r.onEvent(start("fist"), now);
        assertEquals(List.of("press ATTACK"), sink.take());
        r.onEvent(end("fist"), now);
        assertEquals(List.of("release ATTACK"), sink.take());

        settle(ZOMBIE);
        r.onEvent(start("fist"), now);
        assertEquals(List.of("click ATTACK"), sink.take(), "attack is one hit, not a hold");
        r.onEvent(end("fist"), now);
        assertEquals(List.of(), sink.take());

        settle(GameState.idle().holdingFood(true));
        assertEquals(Context.FOOD_AND_HUNGRY, r.context());
        r.onEvent(start("fist"), now);
        assertEquals(List.of("press USE"), sink.take(), "eat = hold use");
        r.onEvent(end("fist"), now);
        assertEquals(List.of("release USE"), sink.take());

        tick(INVENTORY);
        assertEquals(Context.INVENTORY_OPEN, r.context(), "screens switch at once");
        r.onEvent(start("fist"), now);
        assertEquals(List.of("screenClick 0"), sink.take());

        settle(GameState.idle().inWater(true));
        assertEquals(Context.IN_WATER, r.context());
        r.onEvent(start("open_palm"), now);
        assertEquals(List.of("press JUMP"), sink.take(), "swim up");
    }

    @Test
    void notHungryMeansFoodContextDoesNotApply() {
        settle(GameState.idle().holdingFood(false).lookingAtBlock("minecraft:dirt"));
        assertEquals(Context.LOOKING_AT_BLOCK, r.context());
    }

    @Test
    void miningKeepsGoingWhenAMobWalksIntoView() {
        settle(BLOCK);
        r.onEvent(start("fist"), now);
        settle(ZOMBIE);
        assertEquals(Context.LOOKING_AT_MOB, r.context());
        assertEquals(List.of("press ATTACK"), sink.take(), "no extra presses or releases");
        r.onEvent(end("fist"), now);
        assertEquals(List.of("release ATTACK"), sink.take());
    }

    @Test
    void contextMustHoldBeforeSwitching() {
        settle(BLOCK);
        tick(ZOMBIE); // a mob flickers into view for one tick
        assertEquals(Context.LOOKING_AT_BLOCK, r.context());
        tick(BLOCK);
        tick(ZOMBIE); // seen at t
        tick(ZOMBIE); // t + 50
        tick(ZOMBIE); // t + 100
        assertEquals(Context.LOOKING_AT_BLOCK, r.context(), "100 ms is not enough");
        tick(ZOMBIE);
        assertEquals(Context.LOOKING_AT_MOB, r.context(), "150 ms is");
    }

    @Test
    void hittingAVillagerNeedsAConfirmHold() {
        settle(VILLAGER);
        r.onEvent(start("fist"), now);
        assertEquals(List.of(), sink.take());
        assertEquals("attack", r.pendingConfirm());
        r.onFrame(frame("fist", 400), now);
        assertEquals(List.of(), sink.take());
        r.onFrame(frame("fist", 820), now);
        assertEquals(List.of("click ATTACK"), sink.take());
        assertNull(r.pendingConfirm());
        assertEquals(Phase.START, records.get(records.size() - 1).phase(), "attack repeats while held");
        assertEquals("confirmed", records.get(records.size() - 1).detail());
    }

    @Test
    void releasingEarlyCancelsTheConfirm() {
        settle(VILLAGER);
        r.onEvent(start("fist"), now);
        r.onFrame(frame("fist", 300), now);
        r.onEvent(end("fist"), now);
        r.onFrame(frame("neutral", 0), now);
        r.onFrame(frame("fist", 2000), now);
        assertEquals(List.of(), sink.take());
        assertTrue(records.stream().anyMatch(x -> x.phase() == Phase.CONFIRM_CANCELLED));
    }

    @Test
    void hostileMobsNeedNoConfirm() {
        settle(ZOMBIE);
        r.onEvent(start("fist"), now);
        assertEquals(List.of("click ATTACK"), sink.take());
    }

    @Test
    void shieldOrBackOff() {
        settle(ZOMBIE.withShield(true));
        r.onEvent(start("open_palm"), now);
        assertEquals(List.of("press USE"), sink.take());
        r.onEvent(end("open_palm"), now);
        assertEquals(List.of("release USE"), sink.take());
        settle(ZOMBIE);
        r.onEvent(start("open_palm"), now);
        assertEquals(List.of("press BACK"), sink.take());
    }

    @Test
    void swipesChangeHotbarSlot() {
        settle(BLOCK);
        r.onEvent(swipe("right"), now);
        r.onEvent(swipe("left"), now);
        assertEquals(List.of("hotbar 1", "hotbar -1"), sink.take());
    }

    @Test
    void openPalmJumpsWithATap() {
        settle(BLOCK);
        r.onEvent(start("open_palm"), now);
        assertEquals(List.of("tap JUMP"), sink.take());
    }

    @Test
    void stopPalmLocksTheContext() {
        settle(BLOCK);
        r.onEvent(start("open_palm"), now);
        r.onFrame(frame("open_palm", 500), now);
        assertNull(r.lockedContext());
        r.onFrame(frame("open_palm", 1010), now);
        assertEquals(Context.LOOKING_AT_BLOCK, r.lockedContext());
        r.onFrame(frame("open_palm", 1500), now); // still held: does not unlock again
        assertEquals(Context.LOOKING_AT_BLOCK, r.lockedContext());
        r.onEvent(end("open_palm"), now);

        // a mob walks by: fist still mines
        settle(ZOMBIE);
        assertEquals(Context.LOOKING_AT_BLOCK, r.context());
        sink.take();
        r.onEvent(start("fist"), now);
        assertEquals(List.of("press ATTACK"), sink.take());
        r.onEvent(end("fist"), now);

        // inventory still works while locked, and the lock comes back after
        tick(INVENTORY);
        assertEquals(Context.INVENTORY_OPEN, r.context());
        tick(ZOMBIE);
        assertEquals(Context.LOOKING_AT_BLOCK, r.context());

        // hold again to unlock
        r.onFrame(frame("open_palm", 1100), now);
        assertNull(r.lockedContext());
        settle(ZOMBIE);
        assertEquals(Context.LOOKING_AT_MOB, r.context());
    }

    @Test
    void swimmingUpDoesNotLockTheContext() {
        GameState water = GameState.idle().inWater(true);
        settle(water);
        assertEquals(Context.IN_WATER, r.context());
        sink.take();
        r.onEvent(start("open_palm"), now);
        assertEquals(List.of("press JUMP"), sink.take());
        // swim up for 3 s: holding the palm is the action, never a lock
        long until = now + 3000;
        while (now < until) {
            now += 50;
            r.tick(water, now);
            r.onFrame(frame("open_palm", 3000 - (until - now)), now);
        }
        assertNull(r.lockedContext());
        assertTrue(records.stream().noneMatch(x -> x.phase() == Phase.LOCK));
        r.onEvent(end("open_palm"), now);
        assertEquals(List.of("release JUMP"), sink.take());

        // out of the water the fist mines again straight away
        settle(BLOCK);
        assertEquals(Context.LOOKING_AT_BLOCK, r.context());
        r.onEvent(start("fist"), now);
        assertEquals(List.of("press ATTACK"), sink.take());
    }

    @Test
    void shieldingDoesNotLockTheContext() {
        settle(ZOMBIE.withShield(true));
        r.onEvent(start("open_palm"), now);
        r.onFrame(frame("open_palm", 1500), now);
        assertNull(r.lockedContext());
        // the action stopping mid-hold (a screen opens) does not turn the rest of this hold into a lock
        now += 50;
        r.tick(INVENTORY, now);
        r.onFrame(frame("open_palm", 1550), now);
        now += 50;
        r.tick(ZOMBIE.withShield(true), now);
        r.onFrame(frame("open_palm", 1600), now);
        assertEquals(Context.LOOKING_AT_MOB, r.context());
        assertNull(r.lockedContext());
    }

    @Test
    void cameraHandFistTogglesWalking() {
        settle(BLOCK);
        r.onEvent(start("left", "fist"), now);
        assertEquals(List.of("press FORWARD"), sink.take());
        r.onEvent(end("left", "fist"), now);
        assertEquals(List.of(), sink.take(), "toggle keeps walking after the fist opens");
        assertTrue(r.activeActions().contains("walk_forward"));
        r.onEvent(start("left", "fist"), now);
        assertEquals(List.of("release FORWARD"), sink.take());
    }

    @Test
    void cameraHandDoesNotUseContextRules() {
        settle(BLOCK);
        r.onEvent(start("left", "open_palm"), now);
        assertEquals(List.of(), sink.take(), "an open camera hand is just looking around");
        r.onEvent(start("left", "point"), now);
        assertEquals(List.of("click INVENTORY"), sink.take());
    }

    @Test
    void openingAScreenReleasesEverything() {
        settle(BLOCK);
        r.onEvent(start("left", "fist"), now); // walking on
        r.onEvent(start("fist"), now);         // mining
        sink.take();
        tick(INVENTORY);
        List<String> calls = sink.take();
        assertTrue(calls.containsAll(List.of("release FORWARD", "release ATTACK")), calls.toString());
        assertTrue(r.activeActions().isEmpty());
        assertTrue(sink.down.isEmpty());
        // the fist ending later is harmless
        r.onEvent(end("fist"), now);
        assertEquals(List.of(), sink.take());
    }

    @Test
    void watchdogReleasesWhenVisionStops() {
        settle(BLOCK);
        r.onEvent(start("fist"), now);
        sink.take();
        now += 900;
        r.tick(BLOCK, now);
        assertEquals(List.of(), sink.take());
        now += 200;
        r.tick(BLOCK, now);
        assertEquals(List.of("release ATTACK"), sink.take());
        assertTrue(records.get(records.size() - 1).detail().contains("no vision frames"));
    }

    @Test
    void visionLostAndPauseRelease() {
        settle(BLOCK);
        r.onEvent(start("fist"), now);
        r.visionLost();
        assertTrue(sink.down.isEmpty());
        r.onEvent(start("fist"), now);
        r.setEnabled(false);
        assertTrue(sink.down.isEmpty());
        r.onEvent(start("fist"), now);
        assertTrue(sink.down.isEmpty(), "paused: gestures ignored");
        r.setEnabled(true);
        r.onEvent(start("fist"), now);
        assertEquals(java.util.Set.of(Key.ATTACK), sink.down);
    }

    @Test
    void sharedKeysAreReferenceCounted() {
        // swim up holds JUMP from the gesture hand; a custom camera rule also holds JUMP
        RuleTable t = RuleLoader.parse("""
                {"contexts":{"in_water":{"open_palm":"swim_up"}},
                 "camera_hand":{"fist":"swim_up"}}""");
        r.setRules(t);
        settle(GameState.idle().inWater(true));
        r.onEvent(start("open_palm"), now);
        r.onEvent(start("left", "fist"), now);
        assertEquals(List.of("press JUMP"), sink.take());
        r.onEvent(end("open_palm"), now);
        assertEquals(List.of(), sink.take(), "still held by the other hand");
        r.onEvent(end("left", "fist"), now);
        assertEquals(List.of("release JUMP"), sink.take());
    }

    @Test
    void toggleMiningMode() {
        r.setRules(RuleLoader.parse("{\"contexts\":{\"looking_at_block\":{\"fist\":\"mine\"}},\"modes\":{\"mine\":\"toggle\"}}"));
        settle(BLOCK);
        r.onEvent(start("fist"), now);
        r.onEvent(end("fist"), now);
        assertEquals(List.of("press ATTACK"), sink.take());
        r.onEvent(start("fist"), now);
        assertEquals(List.of("release ATTACK"), sink.take());
    }

    @Test
    void confirmMsForCustomActions() {
        r.setRules(RuleLoader.parse("{\"contexts\":{\"default\":{\"point\":\"drop_item\",\"swipe_left\":\"drop_item\"}},\"confirm_ms\":{\"drop_item\":800}}"));
        settle(GameState.idle());
        r.onEvent(start("point"), now);
        r.onFrame(frame("point", 900), now);
        assertEquals(List.of("click DROP"), sink.take());
        r.onEvent(swipe("left"), now);
        assertEquals(List.of(), sink.take(), "a swipe cannot be held to confirm");
        assertEquals(Phase.BLOCKED, records.get(records.size() - 1).phase());
    }

    @Test
    void menusIgnoreGestures() {
        settle(GameState.idle().withScreen(Screen.OTHER));
        assertEquals(Context.MENU, r.context());
        r.onEvent(start("fist"), now);
        r.onEvent(start("left", "fist"), now);
        r.onEvent(swipe("right"), now);
        assertEquals(List.of(), sink.take());
        tick(GameState.notInGame());
        assertEquals(Context.MENU, r.context());
    }

    @Test
    void inventoryActions() {
        tick(INVENTORY);
        r.onEvent(start("open_palm"), now);
        r.onEvent(swipe("right"), now);
        r.onEvent(swipe("left"), now);
        assertEquals(List.of("closeScreen", "quickMove", "screenClick 1"), sink.take());
    }

    @Test
    void lookInputFollowsCameraHand() {
        settle(BLOCK);
        r.onFrame(look("open_palm", 0.3, -0.1, null), now);
        Resolver.Input in = r.lookInput(now);
        assertTrue(in.active());
        assertEquals(0.3, in.x(), 1e-9);
        // fist on the camera hand freezes the view
        r.onFrame(look("fist", 0.3, -0.1, null), now);
        assertFalse(r.lookInput(now).active());
        // stale frame
        r.onFrame(look("open_palm", 0.3, -0.1, null), now);
        assertFalse(r.lookInput(now + 300).active());
        // no look in screens
        tick(INVENTORY);
        r.onFrame(look("open_palm", 0.3, -0.1, null), now);
        assertFalse(r.lookInput(now).active());
        assertTrue(r.cursorInput(now).active(), "camera hand moves the cursor instead");
    }

    @Test
    void lookInputPrefersTheNewestFrameFromTheNetworkThread() {
        settle(BLOCK);
        r.onFrame(look("open_palm", 0.3, -0.1, null), now);
        // A newer frame arrived after the tick: look uses it right away.
        VisionMessage.Frame newer = look("open_palm", -0.2, 0.05, null);
        Resolver.Input in = r.lookInput(now + 20, newer, now + 15);
        assertTrue(in.active() && in.seen());
        assertEquals(-0.2, in.x(), 1e-9);
        // The newest frame already shows a fist: frozen now, not on the next tick, but still seen.
        in = r.lookInput(now + 20, look("fist", -0.2, 0.05, null), now + 15);
        assertFalse(in.active());
        assertTrue(in.seen(), "the indicator still shows where the hand is");
        // Newest frame has no camera hand: stop at once.
        assertFalse(r.lookInput(now + 20, frame("none", 0), now + 15).active());
        // Stale newest frame and stale tick frame: nothing.
        assertFalse(r.lookInput(now + 400, newer, now + 15).active());
        // Paused or in a screen: nothing, whatever the frame says.
        tick(INVENTORY);
        assertFalse(r.lookInput(now, newer, now).active());
    }

    @Test
    void pointMovesTheCursorInInventory() {
        tick(INVENTORY);
        r.onEvent(start("point"), now);
        r.onFrame(look("open_palm", 0.01, 0.0, hand("right", "point", 300, -0.4, 0.2)), now);
        Resolver.Input in = r.cursorInput(now);
        assertEquals(-0.4, in.x(), 1e-9, "the pointing hand wins when it moves more");
        assertTrue(r.activeActions().contains("move_cursor"));
        r.onEvent(end("point"), now);
        assertTrue(r.activeActions().isEmpty());
    }

    @Test
    void latencyIsMeasuredFromCaptureTime() {
        settle(BLOCK);
        r.onEvent(startAt("fist", (now - 42) / 1000.0), now);
        ActionRecord last = records.get(records.size() - 1);
        assertEquals(Phase.START, last.phase());
        assertEquals(42, last.latencyMs(), 0.5);
    }

    @Test
    void reloadingRulesReleasesAndUnlocks() {
        settle(BLOCK);
        r.onEvent(start("fist"), now);
        r.onFrame(frame("open_palm", 1200), now);
        r.setRules(RuleLoader.defaults());
        assertTrue(sink.down.isEmpty());
        assertNull(r.lockedContext());
    }
    // ------------------------------------------------------------ hold to repeat
    @Test
    void holdingPointKeepsPlacing() {
        settle(BLOCK);
        r.onEvent(start("point"), now);
        assertEquals(List.of("click USE"), sink.take(), "fires at once, like a tap");
        assertEquals(List.of(), holdFor(BLOCK, "point", 550), "nothing more before the 600 ms delay");
        assertEquals(List.of("click USE"), holdFor(BLOCK, "point", 50));
        assertEquals(List.of("click USE", "click USE"), holdFor(BLOCK, "point", 500), "then every 250 ms");
        assertTrue(r.activeActions().contains("place"));
        r.onEvent(end("point"), now);
        assertEquals(List.of(), holdFor(BLOCK, "neutral", 1000));
        assertTrue(r.activeActions().isEmpty());
        ActionRecord last = records.stream().filter(x -> x.phase() == Phase.END).reduce((a, b) -> b).orElseThrow();
        assertEquals("4x", last.detail());
        assertEquals(3, records.stream().filter(x -> x.phase() == Phase.REPEAT).count(),
                "first fire is START, the other three REPEAT");
    }

    @Test
    void aQuickGestureStillFiresOnce() {
        settle(BLOCK);
        r.onEvent(start("point"), now);
        holdFor(BLOCK, "point", 400);
        r.onEvent(end("point"), now);
        assertEquals(List.of(), holdFor(BLOCK, "neutral", 1000));
        assertTrue(records.stream().noneMatch(x -> x.phase() == Phase.REPEAT));
    }

    @Test
    void repeatWaitsWhileTheHandIsNotVisible() {
        settle(BLOCK);
        r.onEvent(start("point"), now);
        sink.take();
        // frames keep coming (so no watchdog) but the hand is gone: never fire blind
        assertEquals(List.of(), holdFor(BLOCK, "none", 900));
        // hand back, still pointing: repeats resume
        assertEquals(List.of("click USE"), holdFor(BLOCK, "point", 100));
    }

    @Test
    void repeatStopsWhenNoFramesArrive() {
        settle(BLOCK);
        r.onEvent(start("point"), now);
        sink.take();
        holdFor(BLOCK, "point", 100);
        now += 700; // frames stop; tick only
        r.tick(BLOCK, now);
        assertEquals(List.of(), sink.take(), "stale frame: no repeat");
        now += 400;
        r.tick(BLOCK, now);
        assertTrue(r.activeActions().isEmpty(), "watchdog ends the repeat");
    }

    @Test
    void attackRepeatsAtSwordSpeedAndStopsOnAVillager() {
        settle(ZOMBIE);
        r.onEvent(start("fist"), now);
        assertEquals(List.of("click ATTACK"), sink.take());
        assertEquals(List.of(), holdFor(ZOMBIE, "fist", 600));
        assertEquals(List.of("click ATTACK"), holdFor(ZOMBIE, "fist", 50));
        assertEquals(List.of("click ATTACK"), holdFor(ZOMBIE, "fist", 650));
        // the zombie dies, a villager walks into the crosshair while the fist is still closed
        assertEquals(List.of(), holdFor(VILLAGER, "fist", 2000));
        assertTrue(r.activeActions().isEmpty());
        ActionRecord end = records.stream().filter(x -> x.phase() == Phase.END).reduce((a, b) -> b).orElseThrow();
        assertTrue(end.detail().startsWith("stopped"), end.detail());
    }

    @Test
    void aConfirmedAttackKeepsRepeating() {
        settle(VILLAGER);
        r.onEvent(start("fist"), now);
        r.onFrame(frame("fist", 820), now);
        assertEquals(List.of("click ATTACK"), sink.take());
        assertEquals(List.of("click ATTACK"), holdFor(VILLAGER, "fist", 700), "the player chose this");
    }

    @Test
    void openingAScreenStopsARepeat() {
        settle(BLOCK);
        r.onEvent(start("point"), now);
        sink.take();
        tick(INVENTORY);
        assertTrue(r.activeActions().isEmpty());
        assertEquals(List.of(), holdFor(BLOCK, "point", 1500), "closing the screen does not restart it");
    }

    @Test
    void aSwipeOnARepeatActionFiresOnce() {
        r.setRules(RuleLoader.parse("{\"contexts\":{\"default\":{\"swipe_right\":\"hotbar_next\",\"fist\":\"hotbar_next\"}},"
                + "\"modes\":{\"hotbar_next\":\"repeat\"},\"repeat\":{\"delay_ms\":300,\"every_ms\":100}}"));
        settle(GameState.idle());
        r.onEvent(swipe("right"), now);
        assertEquals(List.of("hotbar 1"), holdFor(GameState.idle(), "neutral", 1000));
        // a held gesture scrolls on: 1 at start, then at 300, 400, 500
        r.onEvent(start("fist"), now);
        assertEquals(List.of("hotbar 1", "hotbar 1", "hotbar 1", "hotbar 1"), holdFor(GameState.idle(), "fist", 500));
    }

    @Test
    void pendingProgressForTheHud() {
        settle(VILLAGER);
        assertEquals(-1, r.pendingProgress());
        r.onEvent(start("fist"), now);
        r.onFrame(frame("fist", 400), now);
        assertEquals(0.5, r.pendingProgress(), 1e-9);
    }
}
