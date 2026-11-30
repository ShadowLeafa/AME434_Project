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
    private boolean lookIndicator = true;
    private double deadZone = 0.06;
    private double fullSpeedAt = 0.40;
    private boolean lookSeen;
    private boolean lookActive;
    private boolean lookTurning;
    private double lookX;
    private double lookY;

    GestureHud(boolean enabled) {
        this.enabled = enabled;
    }

    void setEnabled(boolean on) {
        enabled = on;
    }

    void setLookIndicator(boolean on, double deadZone, double fullSpeedAt) {
        this.lookIndicator = on;
        this.deadZone = deadZone;
        this.fullSpeedAt = Math.max(fullSpeedAt, deadZone + 1e-3);
    }

    /** Camera hand state for the look indicator, set every rendered frame. */
    void setLook(boolean seen, double x, double y, boolean active, boolean turning) {
        lookSeen = seen;
        lookX = x;
        lookY = y;
        lookActive = active;
        lookTurning = turning;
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

    void render(DrawContext dc, Resolver r, boolean visionConnected, boolean cameraRole) {
        MinecraftClient c = MinecraftClient.getInstance();
        if (c.player == null) {
            return;
        }
        TextRenderer tr = c.textRenderer;
        if (lookIndicator && cameraRole && visionConnected && r.enabled() && r.context().isGameplay()) {
            renderLookPad(dc, tr);
        }
        if (!enabled) {
            return;
        }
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

    /**
     * Bottom-right box: the centre is the camera hand's resting spot, the inner square is the dead
     * zone and the edge is full speed. The dot is the hand: white = resting, green = turning,
     * orange = looking frozen by a camera-hand gesture. Lets the player re-centre without looking
     * away from the game.
     */
    private void renderLookPad(DrawContext dc, TextRenderer tr) {
        int half = 18;
        int cx = dc.getScaledWindowWidth() - half - 6;
        int cy = dc.getScaledWindowHeight() - half - 6;
        dc.fill(cx - half, cy - half, cx + half + 1, cy + half + 1, 0x90000000);
        int dz = (int) Math.round(half * deadZone / fullSpeedAt);
        dc.fill(cx - dz, cy - dz, cx + dz + 1, cy + dz + 1, 0x40FFFFFF);
        dc.fill(cx, cy - half, cx + 1, cy + half + 1, 0x30FFFFFF);
        dc.fill(cx - half, cy, cx + half + 1, cy + 1, 0x30FFFFFF);
        String label;
        if (!lookSeen) {
            label = "no hand";
        } else {
            int px = cx + (int) Math.round(half * clamp(lookX / fullSpeedAt));
            int py = cy + (int) Math.round(half * clamp(lookY / fullSpeedAt));
            int color = !lookActive ? 0xFFFFAA00 : lookTurning ? 0xFF55FF55 : 0xFFFFFFFF;
            dc.fill(px - 2, py - 2, px + 2, py + 2, color);
            label = !lookActive ? "look frozen" : "look";
        }
        dc.drawTextWithShadow(tr, label, cx + half - tr.getWidth(label), cy - half - tr.fontHeight - 1, 0xFFD0D0D0);
    }

    private static double clamp(double v) {
        return Math.max(-1, Math.min(1, v));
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
