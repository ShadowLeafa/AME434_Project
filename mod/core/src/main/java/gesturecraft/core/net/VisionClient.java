package gesturecraft.core.net;

import gesturecraft.core.protocol.MessageParser;
import gesturecraft.core.protocol.VisionMessage;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.Consumer;

/**
 * Connects to the vision process ({@code gesturecraft-vision run}) and reads its JSON lines on a
 * background thread. Reconnects on its own, so the game and the vision process can be started in
 * any order. The game thread collects messages with {@link #drain()}.
 */
public final class VisionClient implements AutoCloseable {

    private static final int MAX_QUEUE = 2000;

    private final String host;
    private final int port;
    private final Consumer<String> log;
    private final ConcurrentLinkedQueue<VisionMessage> queue = new ConcurrentLinkedQueue<>();
    private final AtomicInteger queued = new AtomicInteger();
    private final AtomicInteger disconnects = new AtomicInteger();
    private volatile boolean running;
    private volatile boolean connected;
    private volatile VisionMessage.Hello hello;
    private volatile Latest latest;
    private volatile Socket socket;
    private Thread thread;

    public VisionClient(String host, int port, Consumer<String> log) {
        this.host = host;
        this.port = port;
        this.log = log == null ? s -> { } : log;
    }

    public synchronized void start() {
        if (running) {
            return;
        }
        running = true;
        thread = new Thread(this::loop, "GestureCraft vision client");
        thread.setDaemon(true);
        thread.start();
    }

    /** The newest frame and when it arrived ({@link System#currentTimeMillis()}). */
    public record Latest(VisionMessage.Frame frame, long receivedMs) {
    }

    /**
     * The newest {@code frame} message, updated as soon as it is read (not at the next game tick),
     * or {@code null} when not connected. Look control reads this every rendered frame.
     */
    public Latest latestFrame() {
        return latest;
    }

    /** All messages received since the last call, in order. */
    public List<VisionMessage> drain() {
        List<VisionMessage> out = new ArrayList<>();
        VisionMessage m;
        while ((m = queue.poll()) != null) {
            queued.decrementAndGet();
            out.add(m);
        }
        return out;
    }

    public boolean connected() {
        return connected;
    }

    /** Increases every time a connection is lost; compare between ticks to notice a drop. */
    public int disconnects() {
        return disconnects.get();
    }

    /** The {@code hello} of the current connection, or {@code null}. */
    public VisionMessage.Hello hello() {
        return hello;
    }

    public String address() {
        return host + ":" + port;
    }

    @Override
    public void close() {
        running = false;
        Socket s = socket;
        if (s != null) {
            try {
                s.close();
            } catch (IOException ignored) {
                // closing anyway
            }
        }
        if (thread != null) {
            thread.interrupt();
        }
    }

    private void loop() {
        long backoff = 250;
        boolean loggedWaiting = false;
        while (running) {
            try (Socket s = new Socket()) {
                s.connect(new InetSocketAddress(host, port), 1000);
                s.setTcpNoDelay(true);
                socket = s;
                connected = true;
                backoff = 250;
                loggedWaiting = false;
                log.accept("Connected to vision at " + address());
                BufferedReader in = new BufferedReader(new InputStreamReader(s.getInputStream(), StandardCharsets.UTF_8));
                String line;
                while (running && (line = in.readLine()) != null) {
                    VisionMessage m = MessageParser.parse(line);
                    if (m instanceof VisionMessage.Hello h) {
                        hello = h;
                    } else if (m != null) {
                        if (m instanceof VisionMessage.Frame f) {
                            latest = new Latest(f, System.currentTimeMillis());
                        }
                        offer(m);
                    }
                }
            } catch (IOException e) {
                if (!loggedWaiting && running) {
                    log.accept("Waiting for vision at " + address() + " (start `gesturecraft-vision run`)");
                    loggedWaiting = true;
                }
            } finally {
                if (connected) {
                    connected = false;
                    hello = null;
                    latest = null;
                    disconnects.incrementAndGet();
                    if (running) {
                        log.accept("Vision connection closed; reconnecting");
                    }
                }
                socket = null;
            }
            if (!running) {
                break;
            }
            try {
                Thread.sleep(backoff);
            } catch (InterruptedException e) {
                break;
            }
            backoff = Math.min(2000, backoff * 2);
        }
    }

    private void offer(VisionMessage m) {
        // If the game thread stalls (loading a world), drop the oldest messages instead of growing forever.
        while (queued.get() >= MAX_QUEUE && queue.poll() != null) {
            queued.decrementAndGet();
        }
        queue.add(m);
        queued.incrementAndGet();
    }
}
