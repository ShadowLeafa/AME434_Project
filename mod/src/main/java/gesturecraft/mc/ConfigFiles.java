package gesturecraft.mc;

import gesturecraft.core.config.Settings;
import gesturecraft.core.rules.RuleLoader;
import gesturecraft.core.rules.RuleTable;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;

/**
 * {@code .minecraft/config/gesturecraft/settings.json} and {@code rules.json}. Written with the
 * defaults on first start so users and caregivers have a file to edit.
 */
final class ConfigFiles {

    private final Path dir;

    ConfigFiles(Path dir) {
        this.dir = dir;
    }

    Path rulesPath() {
        return dir.resolve("rules.json");
    }

    Path settingsPath() {
        return dir.resolve("settings.json");
    }

    Settings loadSettings() {
        String json = readOrCreate(settingsPath(), new Settings().toJson());
        String upgraded = Settings.upgradeUntouchedLook(json);
        if (upgraded != null) {
            // Look settings never edited: give the player the new snappier look defaults instead.
            json = upgraded;
            try {
                Files.writeString(settingsPath(), json, StandardCharsets.UTF_8);
                GestureCraftClient.LOG.info("Updated unedited look settings in {} to the new defaults", settingsPath());
            } catch (IOException e) {
                GestureCraftClient.LOG.warn("Could not update {}: {}", settingsPath(), e.toString());
            }
        }
        return json == null ? new Settings() : Settings.parse(json);
    }

    RuleTable loadRules() {
        String json = readOrCreate(rulesPath(), RuleLoader.defaultJson());
        if (RuleLoader.isUntouchedOldDefault(json)) {
            // Never edited: give the player the new defaults (hold-to-repeat etc.) instead.
            json = RuleLoader.defaultJson();
            try {
                Files.writeString(rulesPath(), json, StandardCharsets.UTF_8);
                GestureCraftClient.LOG.info("Updated unedited {} to the new built-in defaults", rulesPath());
            } catch (IOException e) {
                GestureCraftClient.LOG.warn("Could not update {}: {}", rulesPath(), e.toString());
            }
        }
        RuleTable t = json == null ? RuleLoader.defaults() : RuleLoader.parse(json);
        for (String w : t.warnings()) {
            GestureCraftClient.LOG.warn("rules.json: {}", w);
        }
        return t;
    }

    private String readOrCreate(Path p, String defaults) {
        try {
            if (!Files.exists(p)) {
                Files.createDirectories(p.getParent());
                Files.writeString(p, defaults, StandardCharsets.UTF_8);
                GestureCraftClient.LOG.info("Wrote default {}", p);
                return defaults;
            }
            return Files.readString(p, StandardCharsets.UTF_8);
        } catch (IOException e) {
            GestureCraftClient.LOG.error("Could not read {}: {}", p, e.toString());
            return null;
        }
    }
}
