package gesturecraft.mc;

import gesturecraft.core.resolve.ActionRecord;
import gesturecraft.core.resolve.Resolver;
import gesturecraft.core.rules.Action;
import gesturecraft.core.rules.Context;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.font.TextRenderer;
import net.minecraft.client.gui.DrawContext;

import java.util.ArrayList;
import java.util.List;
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
            case TAP, START, TOGGLE_ON -> r.action().id().replace('_', ' ');
            case TOGGLE_OFF -> r.action().id().replace('_', ' ') + " off";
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
            head.append(" [no vision]");
        }
        lines.add(head.toString());
        if (r.enabled()) {
            lines.add(mapping(r.currentMapping()));
            if (!r.activeActions().isEmpty()) {
                lines.add("active: " + String.join(", ", r.activeActions()).replace('_', ' '));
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

    private static String mapping(Map<String, Action> m) {
        StringBuilder sb = new StringBuilder();
        for (Map.Entry<String, Action> e : m.entrySet()) {
            if (e.getValue() == Action.NONE) {
                continue;
            }
            if (sb.length() > 0) {
                sb.append("   ");
            }
            sb.append(e.getKey().replace("open_palm", "palm").replace('_', ' '))
                    .append(": ").append(e.getValue().id().replace('_', ' '));
        }
        return sb.toString();
    }

    static String pretty(Context c) {
        String s = c.id().replace('_', ' ');
        return Character.toUpperCase(s.charAt(0)) + s.substring(1);
    }
}
