package gesturecraft.core;

import gesturecraft.core.protocol.HandState;
import gesturecraft.core.protocol.MessageParser;
import gesturecraft.core.protocol.VisionMessage;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.*;

class MessageParserTest {

    // Copied from vision/docs/INTERFACE.md
    static final String HELLO = "{\"type\":\"hello\",\"v\":2,\"profile\":\"default\",\"gestures\":[\"fist\",\"neutral\",\"open_palm\",\"point\"],\"non_action\":[\"none\",\"neutral\"],\"swipe\":true,"
            + "\"roles\":{\"left\":\"camera\",\"right\":\"gestures\"},\"max_hands\":2}";
    static final String FRAME = "{\"type\":\"frame\",\"seq\":1042,\"t\":1763879000.1234,"
            + "\"gesture\":\"fist\",\"held_ms\":640.0,\"raw\":\"fist\",\"confidence\":0.94,"
            + "\"hand\":{\"side\":\"right\",\"handedness\":\"Right\",\"palm\":[0.68,0.47],\"offset\":[0.04,-0.06]},"
            + "\"hands\":{"
            + "\"left\": {\"role\":\"camera\",\"gesture\":\"open_palm\",\"held_ms\":5210.0,\"raw\":\"open_palm\",\"confidence\":1.0,\"palm\":[0.31,0.52],\"offset\":[-0.12,0.03]},"
            + "\"right\":{\"role\":\"gestures\",\"gesture\":\"fist\",\"held_ms\":640.0,\"raw\":\"fist\",\"confidence\":0.94,\"palm\":[0.68,0.47],\"offset\":[0.04,-0.06]}"
            + "},\"look\":[-0.12,0.03],\"latency_ms\":14.2}";

    @Test
    void parsesHello() {
        VisionMessage.Hello h = (VisionMessage.Hello) MessageParser.parse(HELLO);
        assertEquals(2, h.version());
        assertEquals("camera", h.roles().get("left"));
        assertTrue(h.gestures().contains("point"));
        assertEquals(2, h.maxHands());
    }

    @Test
    void parsesV2Frame() {
        VisionMessage.Frame f = (VisionMessage.Frame) MessageParser.parse(FRAME);
        assertEquals(1042, f.seq());
        assertEquals(1763879000.1234, f.t(), 1e-6);
        assertTrue(f.hasLook());
        assertEquals(-0.12, f.lookX(), 1e-9);
        HandState left = f.hands().get("left");
        assertEquals("camera", left.role());
        assertTrue(left.isCamera());
        assertEquals("open_palm", left.gesture());
        HandState right = f.hands().get("right");
        assertEquals("fist", right.gesture());
        assertEquals(640.0, right.heldMs());
        assertEquals(-0.06, right.offsetY(), 1e-9);
    }

    @Test
    void frameWithMissingHandAndNoLook() {
        VisionMessage.Frame f = (VisionMessage.Frame) MessageParser.parse(
                "{\"type\":\"frame\",\"seq\":1,\"t\":1.0,\"gesture\":\"none\",\"hands\":{\"left\":null,\"right\":null},\"look\":null}");
        assertTrue(f.hands().isEmpty());
        assertFalse(f.hasLook());
    }

    @Test
    void parsesV1FrameAsRightGestureHand() {
        VisionMessage.Frame f = (VisionMessage.Frame) MessageParser.parse(
                "{\"type\":\"frame\",\"seq\":5,\"t\":2.0,\"gesture\":\"point\",\"held_ms\":100,\"hand\":{\"handedness\":\"Right\",\"offset\":[0.1,0.2]}}");
        HandState h = f.hands().get("right");
        assertEquals("point", h.gesture());
        assertEquals("gestures", h.role());
        assertEquals(100, h.heldMs());
    }

    @Test
    void parsesEvents() {
        VisionMessage.Event s = (VisionMessage.Event) MessageParser.parse(
                "{\"type\":\"event\",\"seq\":1043,\"t\":1763879000.1567,\"event\":\"start\",\"gesture\":\"fist\",\"hand\":\"right\",\"role\":\"gestures\",\"confidence\":0.94}");
        assertEquals("start", s.kind());
        assertEquals("fist", s.gesture());
        VisionMessage.Event w = (VisionMessage.Event) MessageParser.parse(
                "{\"type\":\"event\",\"seq\":1180,\"t\":1.0,\"event\":\"swipe\",\"direction\":\"left\",\"hand\":\"right\",\"role\":\"gestures\"}");
        assertEquals("left", w.direction());
        // v1 event without hand/role
        VisionMessage.Event v1 = (VisionMessage.Event) MessageParser.parse(
                "{\"type\":\"event\",\"event\":\"end\",\"gesture\":\"fist\",\"held_ms\":1933.4}");
        assertEquals("right", v1.hand());
        assertEquals("gestures", v1.role());
        assertEquals(1933.4, v1.heldMs());
    }

    @Test
    void ignoresJunkAndUnknownTypes() {
        assertNull(MessageParser.parse(""));
        assertNull(MessageParser.parse("{\"type\":\"fram"));
        assertNull(MessageParser.parse("[1,2]"));
        assertNull(MessageParser.parse("{\"type\":\"future_thing\",\"x\":1}"));
        assertNull(MessageParser.parse("{\"no_type\":1}"));
    }
}
