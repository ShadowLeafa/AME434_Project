package gesturecraft.core;

import gesturecraft.core.net.StatusPublisher;
import gesturecraft.core.net.StatusServer;
import gesturecraft.core.net.VisionClient;
import gesturecraft.core.protocol.VisionMessage;
import gesturecraft.core.resolve.Resolver;
import gesturecraft.core.rules.RuleLoader;
import gesturecraft.core.state.GameState;
import org.junit.jupiter.api.Test;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.*;

class NetTest {

    @Test
    void visionClientReadsAndReconnects() throws Exception {
        try (ServerSocket server = new ServerSocket(0)) {
            int port = server.getLocalPort();
            try (VisionClient client = new VisionClient("127.0.0.1", port, null)) {
                client.start();
                try (Socket s = server.accept()) {
                    OutputStream out = s.getOutputStream();
                    out.write((MessageParserTest.HELLO + "\n" + MessageParserTest.FRAME + "\n"
                            + "{\"type\":\"event\",\"event\":\"start\",\"gesture\":\"fist\",\"hand\":\"right\",\"role\":\"gestures\"}\n"
                            + "garbage line\n").getBytes(StandardCharsets.UTF_8));
                    out.flush();
                    List<VisionMessage> got = waitFor(client, 2);
                    assertInstanceOf(VisionMessage.Frame.class, got.get(0));
                    assertInstanceOf(VisionMessage.Event.class, got.get(1));
                    assertTrue(client.connected());
                    assertEquals("default", client.hello().profile());
                }
                // server side closed: client notices and reconnects
                long deadline = System.currentTimeMillis() + 3000;
                while (client.disconnects() == 0 && System.currentTimeMillis() < deadline) {
                    Thread.sleep(10);
                }
                assertEquals(1, client.disconnects());
                server.setSoTimeout(5000);
                try (Socket s2 = server.accept()) {
                    s2.getOutputStream().write((MessageParserTest.FRAME + "\n").getBytes(StandardCharsets.UTF_8));
                    assertEquals(1, waitFor(client, 1).size());
                }
            }
        }
    }

    private static List<VisionMessage> waitFor(VisionClient c, int n) throws InterruptedException {
        List<VisionMessage> got = new ArrayList<>();
        long deadline = System.currentTimeMillis() + 3000;
        while (got.size() < n && System.currentTimeMillis() < deadline) {
            got.addAll(c.drain());
            Thread.sleep(5);
        }
        return got;
    }

    @Test
    void statusServerBroadcasts() throws Exception {
        try (StatusServer server = new StatusServer("127.0.0.1", 0)) {
            server.setHello(StatusPublisher::hello);
            try (Socket s = new Socket("127.0.0.1", server.port());
                 BufferedReader in = new BufferedReader(new InputStreamReader(s.getInputStream(), StandardCharsets.UTF_8))) {
                s.setSoTimeout(3000);
                Resolver r = new Resolver(RuleLoader.defaults(), new RecordingSink(), null);
                r.tick(GameState.idle().lookingAtBlock("minecraft:stone"), 1000);
                StatusPublisher pub = new StatusPublisher(server::broadcast);
                long deadline = System.currentTimeMillis() + 2000;
                while (server.clientCount() == 0 && System.currentTimeMillis() < deadline) {
                    server.poll();
                    Thread.sleep(5);
                }
                pub.maybeSendStatus(r, true, 1000);
                pub.maybeSendStatus(r, true, 1100); // unchanged, < 500 ms: skipped
                pub.maybeSendStatus(r, true, 1600); // heartbeat
                String hello = in.readLine();
                assertTrue(hello.contains("\"type\":\"hello\"") && hello.contains("gesturecraft-mod"), hello);
                String status = in.readLine();
                assertTrue(status.contains("\"context\":\"looking_at_block\""), status);
                assertTrue(status.contains("\"fist\":\"mine\""), status);
                assertTrue(status.contains("\"target_id\":\"minecraft:stone\""), status);
                assertTrue(in.readLine().contains("\"t\":1.6"));
            }
        }
    }
}
