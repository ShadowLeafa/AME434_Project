package gesturecraft.core;

import gesturecraft.core.resolve.ActionSink;
import gesturecraft.core.rules.Key;

import java.util.ArrayList;
import java.util.EnumSet;
import java.util.List;
import java.util.Set;

/** Records sink calls as short strings like "press ATTACK" and tracks which keys are down. */
public final class RecordingSink implements ActionSink {

    public final List<String> calls = new ArrayList<>();
    public final Set<Key> down = EnumSet.noneOf(Key.class);

    public List<String> take() {
        List<String> out = new ArrayList<>(calls);
        calls.clear();
        return out;
    }

    @Override
    public void press(Key key) {
        calls.add("press " + key);
        down.add(key);
    }

    @Override
    public void release(Key key) {
        calls.add("release " + key);
        down.remove(key);
    }

    @Override
    public void click(Key key) {
        calls.add("click " + key);
    }

    @Override
    public void tap(Key key) {
        calls.add("tap " + key);
    }

    @Override
    public void hotbar(int delta) {
        calls.add("hotbar " + delta);
    }

    @Override
    public void screenClick(int button) {
        calls.add("screenClick " + button);
    }

    @Override
    public void screenQuickMove() {
        calls.add("quickMove");
    }

    @Override
    public void closeScreen() {
        calls.add("closeScreen");
    }
}
