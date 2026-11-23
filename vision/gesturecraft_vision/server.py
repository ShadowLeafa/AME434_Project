"""Local gesture stream: newline-delimited JSON over TCP on 127.0.0.1.

This is the hand-off point to the context resolver. Any number of clients
can connect; each receives every message. See docs/INTERFACE.md for the
message format.
"""

from __future__ import annotations

import json
import socket
import threading
from typing import Dict, List

PROTOCOL_VERSION = 1
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 4765


class GestureServer:
    """Broadcasts JSON messages to all connected clients.

    ``send`` never blocks the vision loop: a client that cannot keep up
    (its socket buffer is full) is disconnected.
    """

    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, hello: Dict | None = None):
        self.host = host
        self.hello = hello or {}
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((host, port))
        self._sock.listen()
        self.port = self._sock.getsockname()[1]
        self._clients: List[socket.socket] = []
        self._lock = threading.Lock()
        self._running = True
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    @property
    def client_count(self) -> int:
        with self._lock:
            return len(self._clients)

    def _accept_loop(self) -> None:
        while self._running:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                break
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            try:
                conn.sendall(encode({"type": "hello", "v": PROTOCOL_VERSION, **self.hello}))
            except OSError:
                conn.close()
                continue
            conn.setblocking(False)
            with self._lock:
                self._clients.append(conn)

    def send(self, message: Dict) -> None:
        data = encode(message)
        with self._lock:
            alive = []
            for c in self._clients:
                try:
                    sent = c.send(data)
                    if sent != len(data):
                        raise BlockingIOError
                    alive.append(c)
                except (BlockingIOError, OSError):
                    c.close()
            self._clients = alive

    def close(self) -> None:
        self._running = False
        try:
            self._sock.close()
        except OSError:
            pass
        with self._lock:
            for c in self._clients:
                c.close()
            self._clients = []

    def __enter__(self) -> "GestureServer":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def encode(message: Dict) -> bytes:
    return (json.dumps(message, separators=(",", ":")) + "\n").encode("utf-8")
