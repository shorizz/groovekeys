"""Lets a terminal window talk to a groovekeys that's already running (for example
the background copy that "start with Windows" runs), and keeps it to one copy.

- A listener on 127.0.0.1 (a free port; nothing outside this computer can reach it)
  with a random 32-byte key: the connection starts with an HMAC challenge, so only
  a program that can read the key may connect.
- The key, address and process id are in %LOCALAPPDATA%/groovekeys/running.json,
  inside your own user folder.
- Messages are small JSON objects (never pickles), at most 64 KB.
"""
import json
import os
import secrets
import threading
from multiprocessing.connection import AuthenticationError, Client, Listener
from pathlib import Path

RUN_FILE = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "groovekeys" / "running.json"
MAX_MESSAGE = 65536


class Server:
    """Answers {"cmd": ..., "arg": ...} messages with handler(cmd, arg) -> JSON-able."""

    def __init__(self, handler):
        self.handler = handler
        self.key = secrets.token_bytes(32)
        self.listener = Listener(("127.0.0.1", 0), authkey=self.key)
        self.address = self.listener.address
        self.closed = False

    def start(self):
        threading.Thread(target=self._accept_loop, daemon=True).start()
        try:
            RUN_FILE.parent.mkdir(parents=True, exist_ok=True)
            RUN_FILE.write_text(json.dumps({"address": list(self.address), "authkey": self.key.hex(),
                                            "pid": os.getpid()}), encoding="utf-8")
        except OSError:
            pass

    def _accept_loop(self):
        while not self.closed:
            try:
                conn = self.listener.accept()
            except (AuthenticationError, EOFError, ConnectionError):
                continue                           # wrong key or a dropped attempt: ignore it
            except OSError:
                break                              # listener closed
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        with conn:
            while not self.closed:
                try:
                    msg = json.loads(conn.recv_bytes(MAX_MESSAGE))
                    reply = self.handler(str(msg.get("cmd")), msg.get("arg"))
                except (EOFError, OSError):
                    break
                except Exception as e:             # bad message or handler error: say so, keep going
                    reply = {"error": str(e)}
                try:
                    conn.send_bytes(json.dumps(reply).encode("utf-8"))
                except (EOFError, OSError):
                    break

    def close(self):
        self.closed = True
        try:
            self.listener.close()
        except OSError:
            pass
        try:
            if json.loads(RUN_FILE.read_text(encoding="utf-8")).get("pid") == os.getpid():
                RUN_FILE.unlink()
        except (OSError, ValueError):
            pass


class Remote:
    """A connection to a running groovekeys."""

    def __init__(self, address, key):
        self.conn = Client(tuple(address), authkey=key)
        self.lock = threading.Lock()

    def call(self, cmd, arg=None):
        with self.lock:
            self.conn.send_bytes(json.dumps({"cmd": cmd, "arg": arg}).encode("utf-8"))
            return json.loads(self.conn.recv_bytes(MAX_MESSAGE))

    def close(self):
        try:
            self.conn.close()
        except OSError:
            pass


def find_running():
    """A Remote to the groovekeys that's already running, or None."""
    try:
        info = json.loads(RUN_FILE.read_text(encoding="utf-8"))
        remote = Remote(info["address"], bytes.fromhex(info["authkey"]))
        if remote.call("ping") == {"ok": True}:
            return remote
        remote.close()
    except Exception:
        pass
    return None
