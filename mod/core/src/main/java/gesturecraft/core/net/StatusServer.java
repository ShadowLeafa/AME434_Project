package gesturecraft.core.net;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.ByteBuffer;
import java.nio.channels.ServerSocketChannel;
import java.nio.channels.SocketChannel;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Iterator;
import java.util.List;
import java.util.function.Supplier;

/**
 * Broadcasts newline-delimited JSON to any local client (the overlay, a logger, {@code
 * gesturecraft-vision listen --port 4766}). Non-blocking and thread-free: the game thread calls
 * {@link #broadcast}, which also accepts new clients. A client that cannot keep up is dropped.
 */
public final class StatusServer implements AutoCloseable {

    private final ServerSocketChannel server;
    private final List<SocketChannel> clients = new ArrayList<>();
    private Supplier<String> hello = () -> null;

    public StatusServer(String host, int port) throws IOException {
        server = ServerSocketChannel.open();
        server.bind(new InetSocketAddress(host, port));
        server.configureBlocking(false);
    }

    public int port() {
        try {
            return ((InetSocketAddress) server.getLocalAddress()).getPort();
        } catch (IOException e) {
            return -1;
        }
    }

    /** First line each new client receives. */
    public void setHello(Supplier<String> hello) {
        this.hello = hello;
    }

    public int clientCount() {
        return clients.size();
    }

    /** Accepts waiting clients without sending anything. */
    public void poll() {
        try {
            SocketChannel c;
            while ((c = server.accept()) != null) {
                c.configureBlocking(false);
                c.socket().setTcpNoDelay(true);
                String h = hello.get();
                if (h == null || write(c, h)) {
                    clients.add(c);
                }
            }
        } catch (IOException ignored) {
            // server closed
        }
    }

    public void broadcast(String jsonLine) {
        poll();
        for (Iterator<SocketChannel> it = clients.iterator(); it.hasNext(); ) {
            if (!write(it.next(), jsonLine)) {
                it.remove();
            }
        }
    }

    private static boolean write(SocketChannel c, String line) {
        ByteBuffer buf = ByteBuffer.wrap((line + "\n").getBytes(StandardCharsets.UTF_8));
        try {
            c.write(buf);
            if (buf.hasRemaining()) {
                throw new IOException("client too slow");
            }
            return true;
        } catch (IOException e) {
            try {
                c.close();
            } catch (IOException ignored) {
                // dropping it
            }
            return false;
        }
    }

    @Override
    public void close() {
        for (SocketChannel c : clients) {
            try {
                c.close();
            } catch (IOException ignored) {
                // closing
            }
        }
        clients.clear();
        try {
            server.close();
        } catch (IOException ignored) {
            // closing
        }
    }
}
