package gesturecraft.mc;

import gesturecraft.core.resolve.ActionRecord;
import gesturecraft.core.resolve.Resolver;
import gesturecraft.core.rules.Action;
import gesturecraft.core.rules.Context;
import gesturecraft.core.rules.Mode;
import gesturecraft.core.rules.RuleTable;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.font.TextRenderer;
import net.minecraft.client.gui.DrawContext;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * A small in-game readout: current context and what each gesture does right now. This is a
 * debugging aid; the real overlay and settings UI read the status stream instead
 * (mod/docs/STATUS.md).
 */
final class GestureHud {

    private boolean enabled;
    private String flash;
    private long flashUntil;
    private int warnings;

    GestureHud(boolean enabled) {
        this.enabled = enabled;
    }

    void setEnabled(boolean on) {
        enabled = on;
    }

    void setWarnings(int n) {
        warnings = n;
    }

    void onAction(ActionRecord r) {
        String text = switch (r.phase()) {
            case TAP, START -> label(r.action());
            case REPEAT -> label(r.action()) + " x" + r.detail();
            case END -> r.detail() != null && r.detail().startsWith("stopped") ? label(r.action()) + " " + r.detail() : null;
            case TOGGLE_ON -> label(r.action()) + " ON (same gesture again to stop)";
            case TOGGLE_OFF -> label(r.action()) + " off";
            case CONFIRM_PENDING -> "hold to confirm: " + r.action().id().replace('_', ' ');
            case LOCK -> "context locked";
            case UNLOCK -> "context unlocked";
            case RELEASE_ALL -> "released (" + r.detail() + ")";
            case BLOCKED -> r.detail();
            default -> null;
        };
        if (text != null) {
            flash = text;
            flashUntil = System.currentTimeMillis() + 1200;
        }
    }

    void render(DrawContext dc, Resolver r, boolean visionConnected) {
        if (!enabled) {
            return;
        }
        MinecraftClient c = MinecraftClient.getInstance();
        if (c.player == null) {
            return;
        }
        TextRenderer tr = c.textRenderer;
        List<String> lines = new ArrayList<>();
        StringBuilder head = new StringBuilder("GestureCraft: ").append(pretty(r.context()));
        if (r.lockedContext() != null) {
            head.append(" [locked]");
        }
        if (!r.enabled()) {
            head.append(" [paused, F8]");
        } else if (!visionConnected) {
            head.append(" [no vision: start gesturecraft-vision run]");
        }
        lines.add(head.toString());
        if (r.enabled()) {
            RuleTable rules = r.rules();
            lines.add(mapping(r.currentMapping(), rules));
            if (r.context().isGameplay() && !rules.cameraHandMapping().isEmpty()) {
                lines.add("camera hand  " + mapping(rules.cameraHandMapping(), rules));
            }
            if (!r.activeActions().isEmpty()) {
                lines.add("active: " + String.join(", ", r.activeActions()).replace('_', ' '));
            }
            String pending = r.pendingConfirm();
            if (pending != null) {
                lines.add("keep holding: " + pending.replace('_', ' ') + " " + bar(r.pendingProgress()));
            }
        }
        if (flash != null && System.currentTimeMillis() < flashUntil) {
            lines.add("> " + flash);
        }
        if (warnings > 0) {
            lines.add(warnings + " rule warning(s), see log");
        }
        int w = 0;
        for (String s : lines) {
            w = Math.max(w, tr.getWidth(s));
        }
        int x = 4;
        int y = 4;
        int lh = tr.fontHeight + 2;
        dc.fill(x - 2, y - 2, x + w + 2, y + lines.size() * lh, 0x90000000);
        int color = 0xFFFFFFFF;
        for (String s : lines) {
            dc.drawTextWithShadow(tr, s, x, y, color);
            y += lh;
            color = 0xFFD0D0D0;
        }
    }

    /** "fist: mine (hold)   point: place (repeat)": what each gesture does and how it follows the hand. */
    private static String mapping(Map<String, Action> m, RuleTable rules) {
        StringBuilder sb = new StringBuilder();
        for (Map.Entry<String, Action> e : m.entrySet()) {
            Action a = e.getValue();
            if (a == Action.NONE) {
                continue;
            }
            if (sb.length() > 0) {
                sb.append("   ");
            }
            sb.append(e.getKey().replace("open_palm", "palm").replace('_', ' '))
                    .append(": ").append(label(a));
            Mode mode = rules.mode(a);
            if (mode != Mode.TAP && mode != Mode.CONTINUOUS && !e.getKey().startsWith("swipe")) {
                sb.append(" (").append(mode.name().toLowerCase(Locale.ROOT)).append(')');
            }
        }
        return sb.toString();
    }

    private static String label(Action a) {
        return a.id().replace('_', ' ');
    }

    /** Ten-step text progress bar, e.g. [|||||.....]. */
    private static String bar(double progress) {
        int n = (int) Math.round(Math.max(0, Math.min(1, progress)) * 10);
        return "[" + "|".repeat(n) + ".".repeat(10 - n) + "]";
    }

    static String pretty(Action a) {
        String s = label(a);
        return Character.toUpperCase(s.charAt(0)) + s.substring(1);
    }

    static String pretty(Context c) {
        String s = c.id().replace('_', ' ');
        return Character.toUpperCase(s.charAt(0)) + s.substring(1);
    }
}
