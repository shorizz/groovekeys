"""groovekeys with a control page.

    python -m groovekeys            # opens the control page in your browser
    python -m groovekeys --preview  # same, without touching the keyboard
    python -m groovekeys --stay     # "always on": keeps running without the page
                                      # (what the Startup shortcut uses)

A small web server on 127.0.0.1 (a random port; nothing outside this computer can
reach it) serves ui/index.html and a live status stream. Safety:
- the page lives at http://groovekeys.localhost:4747 on every computer (browsers send
  *.localhost to this computer; another port is used if 4747 is taken),
- Host header must be groovekeys.localhost, localhost or 127.0.0.1 with our port
  (blocks DNS rebinding),
- changes need the page's secret token and a matching Origin (other websites
  can't drive it),
- normally, closing the tab stops groovekeys a few seconds later and restores
  the light; with --stay it keeps going until Quit.
Only one copy runs: starting it again just opens the running copy's page.
Settings are remembered in %APPDATA%/groovekeys/settings.json.
"""
import argparse
import json
import os
import secrets
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .lights import NoLight, open_light

UI_FILE = Path(__file__).with_name("ui") / "index.html"
SETTINGS_FILE = Path(os.environ.get("APPDATA") or Path.home()) / "groovekeys" / "settings.json"
RUN_FILE = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "groovekeys" / "running.json"
# One mode, nothing to tune (user's call): flash on every beat, sync at 0 ms. Kick
# flashes still run behind the scenes while it learns or re-locks the beat, and
# take over completely if the beat model isn't available. (half / accent / kick
# patterns and the sync/calm settings remain in the terminal tool, groovekeys.cli.)
PATTERN = "every"
DEFAULTS = {"autostart": True}
PORT = 4747                # same address on every computer: http://groovekeys.localhost:4747
HOSTS = ("groovekeys.localhost", "localhost", "127.0.0.1")
BYE_GRACE = 4.0            # seconds after the tab closes before shutting down
NO_PAGE_GRACE = 15.0       # shut down if no page has been connected for this long
STREAM_HZ = 20


def load_settings():
    s = dict(DEFAULTS)
    try:
        saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        s.update({k: v for k, v in saved.items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return clean(s)


def clean(s):
    """Validate settings, falling back to defaults (old keys like pattern/offset are dropped)."""
    out = dict(DEFAULTS)
    out["autostart"] = bool(s.get("autostart", out["autostart"]))
    return out


def save_settings(s):
    try:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(s, indent=1), encoding="utf-8")
    except OSError:
        pass


class App:
    def __init__(self, preview=False, stay=False):
        self.preview = preview
        self.stay = stay                       # always-on mode: don't quit when the page closes
        self.settings = load_settings()
        self.token = secrets.token_urlsafe(24)
        self.engine = None
        self.light_name = None
        self.model = None
        self.model_status = "loading"          # loading | ready | unavailable: <why>
        self.error = None
        self.lock = threading.RLock()
        self.streams_lock = threading.Lock()
        self.streams = 0
        self.last_page = time.monotonic() + NO_PAGE_GRACE     # extra time for the browser to open
        self.bye_at = None
        self.done = threading.Event()
        self._always_on_cached = self.always_on()

    # ------------------------------------------------------------ engine
    def prepare(self):
        """Load the beat model (a few seconds), then start if autostart is on."""
        from .cli import beat_model_problem
        problem = beat_model_problem()
        if problem:
            self.model_status = f"unavailable: {problem}"
        else:
            try:
                from .beatthis import BeatThis
                from .engine import MODEL_THREADS
                self.model = BeatThis(threads=MODEL_THREADS)
                self.model_status = "ready"
            except Exception as e:                 # e.g. blocked or corrupt file: kick flashes still work
                self.model_status = f"unavailable: {e}"
        if self.settings["autostart"]:
            self.start()

    def start(self):
        from .engine import Engine
        with self.lock:
            if self.engine is not None:
                return
            self.error = None
            try:
                light = open_light(preview=self.preview)
            except NoLight as e:
                self.error = f"No keyboard light I can control: {e}"
                return
            beats = PATTERN if self.model is not None else None   # no model: kick flashes only
            engine = Engine(light, beats=beats, model=self.model)
            try:
                engine.start()
            except Exception as e:
                light.restore()
                self.error = f"Couldn't start listening: {e}"
                return
            self.engine = engine
            self.light_name = light.name

    def stop(self):
        with self.lock:
            engine, self.engine = self.engine, None
        if engine is not None:
            engine.stop()                          # restores the keyboard light

    def set_always_on(self, on):
        try:
            from .startup import set_start_with_windows
            set_start_with_windows(bool(on))
            self._always_on_cached = bool(on)
            self.error = None
        except Exception as e:
            self.error = f"Couldn't change 'start with Windows': {e}"

    def always_on(self):
        try:
            from .startup import start_with_windows
            return start_with_windows()
        except Exception:
            return False

    def change(self, updates):
        if "always_on" in updates:
            self.set_always_on(updates.pop("always_on"))
        with self.lock:
            self.settings = clean({**self.settings, **updates})
            save_settings(self.settings)

    def state(self):
        e = self.engine
        snap = e.snapshot() if e is not None else {"running": False}
        return {**snap, "settings": self.settings, "model": self.model_status,
                "light": self.light_name, "preview": self.preview, "error": self.error,
                "always_on": self._always_on_cached, "stay": self.stay, "windows": sys.platform == "win32"}

    # ------------------------------------------------------------ lifetime
    def watch(self):
        """Quit when the page is gone (tab closed, browser closed), unless always on."""
        while not self.done.wait(0.5):
            self._always_on_cached = self.always_on()
            if self.stay:
                continue
            now = time.monotonic()
            if self.streams > 0:
                self.last_page = now
            if self.bye_at is not None and now >= self.bye_at and self.streams == 0:
                break
            if self.streams == 0 and now - self.last_page > NO_PAGE_GRACE:
                break
        self.shutdown()

    def shutdown(self):
        self.stop()
        self.done.set()


def make_handler(app, port_ref):
    class Handler(BaseHTTPRequestHandler):
        server_version = "groovekeys"
        sys_version = ""                       # don't announce the Python version

        def log_message(self, *args):          # keep the console quiet
            pass

        def end_headers(self):
            """Security headers on every response (no CORS headers: other sites can't read us)."""
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")                 # no framing (clickjacking)
            self.send_header("Cross-Origin-Opener-Policy", "same-origin")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            super().end_headers()

        def do_OPTIONS(self):                  # no CORS preflight: cross-site requests stay blocked
            self._send(405, b"", "text/plain")

        do_PUT = do_DELETE = do_PATCH = do_OPTIONS

        def _host_ok(self):
            port = port_ref[0]
            return self.headers.get("Host") in {f"{h}:{port}" for h in HOSTS}

        def _origin_ok(self):
            port = port_ref[0]
            return self.headers.get("Origin") in {f"http://{h}:{port}" for h in HOSTS}

        def _send(self, code, body=b"", ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, b"forbidden", "text/plain")
            url = urlparse(self.path)
            if url.path == "/":
                nonce = secrets.token_urlsafe(16)     # only this page's own script/style may run
                html = (UI_FILE.read_text(encoding="utf-8")
                        .replace("__TOKEN__", app.token).replace("__NONCE__", nonce))
                body = html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Content-Security-Policy",
                                 f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
                                 "connect-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'; "
                                 "frame-ancestors 'none'")
                self.end_headers()
                self.wfile.write(body)
                return
            if url.path == "/api/stream":
                if not secrets.compare_digest(parse_qs(url.query).get("token", [""])[0], app.token):
                    return self._send(403, b"forbidden", "text/plain")
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                with app.streams_lock:
                    app.streams += 1
                app.bye_at = None
                try:
                    while not app.done.is_set():
                        data = json.dumps(app.state()).encode("utf-8")
                        self.wfile.write(b"data: " + data + b"\n\n")
                        self.wfile.flush()
                        time.sleep(1 / STREAM_HZ)
                except (ConnectionError, OSError):
                    pass
                finally:
                    with app.streams_lock:
                        app.streams -= 1
                    app.last_page = time.monotonic()
                return
            self._send(404, b"not found", "text/plain")

        def do_POST(self):
            url = urlparse(self.path)
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length > 10_000:
                return self._send(413, b"too large", "text/plain")
            raw = self.rfile.read(length) if length else b""       # read first, so a refusal is clean
            token = self.headers.get("X-Token") or parse_qs(url.query).get("token", [""])[0]
            if not (self._host_ok() and self._origin_ok() and secrets.compare_digest(token, app.token)):
                return self._send(403, b"forbidden", "text/plain")
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                return self._send(400, b'{"error": "bad json"}')
            if url.path == "/api/start":
                threading.Thread(target=app.start, daemon=True).start()
            elif url.path == "/api/stop":
                threading.Thread(target=app.stop, daemon=True).start()
            elif url.path == "/api/settings":
                if not isinstance(body, dict):
                    return self._send(400, b'{"error": "expected an object"}')
                app.change(body)
            elif url.path == "/api/bye":
                app.bye_at = time.monotonic() + BYE_GRACE
            elif url.path == "/api/quit":
                threading.Thread(target=app.shutdown, daemon=True).start()
            else:
                return self._send(404, b'{"error": "not found"}')
            self._send(200, json.dumps({"ok": True}).encode())

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # Windows' SO_REUSEADDR would let another program bind our port too; don't allow it.
    allow_reuse_address = sys.platform != "win32"


def make_server(app, port_ref):
    """Listen on 127.0.0.1:PORT, or a free port if PORT is taken."""
    handler = make_handler(app, port_ref)
    try:
        server = Server(("127.0.0.1", PORT), handler)
    except OSError:
        server = Server(("127.0.0.1", 0), handler)
    port_ref[0] = server.server_address[1]
    return server


def running_copy():
    """The address of a groovekeys that's already running, or None."""
    try:
        info = json.loads(RUN_FILE.read_text(encoding="utf-8"))
        import urllib.request
        # check via 127.0.0.1: Python can't always resolve *.localhost, browsers can
        with urllib.request.urlopen(info["check"], timeout=1.5) as r:
            return info["url"] if r.status == 200 else None
    except Exception:
        return None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="groovekeys", description="Flash your keyboard backlight to the music.")
    ap.add_argument("--preview", action="store_true", help="don't touch the keyboard, just show what it would do")
    ap.add_argument("--no-browser", action="store_true", help="don't open the browser (print the address)")
    ap.add_argument("--stay", action="store_true",
                    help="always on: keep running when the page is closed (Quit on the page stops it)")
    args = ap.parse_args(argv)

    other = running_copy()
    if other:                                   # already running: just show its page
        print(f"groovekeys is already running at {other}", flush=True)
        if not args.no_browser:
            webbrowser.open(other)
        return

    app = App(preview=args.preview, stay=args.stay)
    port_ref = [0]
    server = make_server(app, port_ref)
    url = f"http://groovekeys.localhost:{port_ref[0]}/"
    check = f"http://127.0.0.1:{port_ref[0]}/"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=app.prepare, daemon=True).start()
    try:
        RUN_FILE.parent.mkdir(parents=True, exist_ok=True)
        RUN_FILE.write_text(json.dumps({"url": url, "check": check, "pid": os.getpid()}), encoding="utf-8")
    except OSError:
        pass
    print(f"groovekeys is running at {url}  (also {check})", flush=True)
    if args.stay:
        print("Always on: it keeps running when the page is closed. Use Quit on the page to stop.", flush=True)
    else:
        print("Close the page (or press Ctrl+C here) to stop. Your keyboard light is put back.", flush=True)
    if not args.no_browser and not args.stay:
        webbrowser.open(url)
    try:
        app.watch()
    except KeyboardInterrupt:
        app.shutdown()
    finally:
        server.shutdown()
        try:
            if json.loads(RUN_FILE.read_text(encoding="utf-8")).get("pid") == os.getpid():
                RUN_FILE.unlink()
        except (OSError, ValueError):
            pass
        print("Stopped. Keyboard light restored.", flush=True)


if __name__ == "__main__":
    main()
