package gesturecraft.core;

import gesturecraft.core.net.VisionClient;
import gesturecraft.core.protocol.VisionMessage;
import gesturecraft.core.resolve.ActionSink;
import gesturecraft.core.resolve.Resolver;
import gesturecraft.core.rules.Key;
import gesturecraft.core.rules.RuleLoader;
import gesturecraft.core.rules.RuleTable;
import gesturecraft.core.state.GameState;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Locale;

/**
 * Runs the resolver against the live vision stream with a pretend game state, printing what the
 * mod would do. No Minecraft needed:
 *
 * <pre>
 *   ./gradlew -p core run --args="--state block"
 *   ./gradlew -p core run --args="--state mob --rules ~/.minecraft/config/gesturecraft/rules.json"
 * </pre>
 *
 * States: none, block, mob, villager, food, water, inventory, menu.
 */
public final class DryRun {

    private DryRun() {
    }

    public static void main(String[] args) throws Exception {
        String host = "127.0.0.1";
        int port = 4765;
        String stateName = "block";
        RuleTable rules = RuleLoader.defaults();
        for (int i = 0; i < args.length; i++) {
            switch (args[i]) {
                case "--host" -> host = args[++i];
                case "--port" -> port = Integer.parseInt(args[++i]);
                case "--state" -> stateName = args[++i];
                case "--rules" -> rules = RuleLoader.parse(Files.readString(Path.of(args[++i])));
                default -> {
                    System.err.println("unknown option " + args[i]);
                    System.exit(2);
                }
            }
        }
        rules.warnings().forEach(w -> System.out.println("rules warning: " + w));
        GameState state = state(stateName);
        Resolver resolver = new Resolver(rules, new PrintSink(), r -> System.out.printf(Locale.ROOT,
                "  -> %-17s %-20s ctx=%-16s gesture=%s hand=%s%s%s%n", r.phase(), r.action().id(),
                r.context().id(), r.gesture(), r.hand(),
                r.latencyMs() >= 0 ? String.format(Locale.ROOT, " latency=%.0fms", r.latencyMs()) : "",
                r.detail() == null ? "" : " (" + r.detail() + ")"));
        try (VisionClient client = new VisionClient(host, port, System.out::println)) {
            client.start();
            System.out.println("Dry run, pretend game state: " + stateName + ". Ctrl+C to stop.");
            int disconnects = 0;
            while (true) {
                long now = System.currentTimeMillis();
                if (client.disconnects() != disconnects) {
                    disconnects = client.disconnects();
                    resolver.visionLost();
                }
                resolver.tick(state, now);
                for (VisionMessage m : client.drain()) {
                    resolver.onMessage(m, now);
                }
                Thread.sleep(50);
            }
        }
    }

    static GameState state(String name) {
        GameState s = GameState.idle();
        return switch (name) {
            case "none" -> s;
            case "block" -> s.lookingAtBlock("minecraft:stone");
            case "mob" -> s.lookingAtEntity(GameState.EntityKind.HOSTILE, "minecraft:zombie");
            case "villager" -> s.lookingAtEntity(GameState.EntityKind.PROTECTED, "minecraft:villager");
            case "food" -> s.holdingFood(true);
            case "water" -> s.inWater(true);
            case "inventory" -> s.withScreen(GameState.Screen.INVENTORY);
            case "menu" -> s.withScreen(GameState.Screen.OTHER);
            default -> throw new IllegalArgumentException("unknown state " + name);
        };
    }

    private static final class PrintSink implements ActionSink {
        @Override
        public void press(Key key) {
            System.out.println("press   " + key);
        }

        @Override
        public void release(Key key) {
            System.out.println("release " + key);
        }

        @Override
        public void click(Key key) {
            System.out.println("click   " + key);
        }

        @Override
        public void tap(Key key) {
            System.out.println("tap     " + key);
        }

        @Override
        public void hotbar(int delta) {
            System.out.println("hotbar  " + (delta > 0 ? "+" : "") + delta);
        }

        @Override
        public void screenClick(int button) {
            System.out.println("screen click " + (button == 0 ? "left" : "right"));
        }

        @Override
        public void screenQuickMove() {
            System.out.println("screen shift-click");
        }

        @Override
        public void closeScreen() {
            System.out.println("close screen");
        }
    }
}
