"""The control page's server: security checks and settings (no keyboard, no audio)."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from groovekeys import app as app_mod


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setattr(app_mod, "SETTINGS_FILE", tmp_path / "settings.json")
    a = app_mod.App(preview=True)
    a.model_status = "unavailable: test"
    port = [0]
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app_mod.make_handler(a, port))
    port[0] = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield a, port[0]
    a.done.set()
    srv.shutdown()


def request(port, path, method="GET", host=None, origin="auto", token=None, body=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Host", host or f"127.0.0.1:{port}")
    if origin == "auto":
        origin = f"http://127.0.0.1:{port}"
    if origin:
        req.add_header("Origin", origin)
    if token:
        req.add_header("X-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_page_is_served_with_its_token(server):
    a, port = server
    status, body = request(port, "/")
    assert status == 200 and a.token.encode() in body and b"__TOKEN__" not in body
    assert b"__NONCE__" not in body and b"innerHTML" not in body


def raw_headers(port, path="/", method="GET"):
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request(method, path, headers={"Host": f"127.0.0.1:{port}"})
    r = c.getresponse()
    r.read()
    return r.status, {k.lower(): v for k, v in r.getheaders()}


def test_security_headers_and_strict_csp(server):
    _, port = server
    status, h = raw_headers(port)
    csp = h["content-security-policy"]
    assert "unsafe-inline" not in csp and "frame-ancestors 'none'" in csp and "'nonce-" in csp
    assert h["x-frame-options"] == "DENY" and h["x-content-type-options"] == "nosniff"
    assert "access-control-allow-origin" not in h                  # no CORS
    assert "python" not in h.get("server", "").lower()
    status, h = raw_headers(port, "/api/settings", "OPTIONS")      # no preflight for other sites
    assert status == 405 and "access-control-allow-origin" not in h


def test_each_page_load_gets_a_new_nonce(server):
    import re
    _, port = server
    n1 = re.search(rb'nonce="([^"]+)"', request(port, "/")[1]).group(1)
    n2 = re.search(rb'nonce="([^"]+)"', request(port, "/")[1]).group(1)
    assert n1 != n2


def test_groovekeys_localhost_address_works(server):
    a, port = server
    assert request(port, "/", host=f"groovekeys.localhost:{port}")[0] == 200
    status, _ = request(port, "/api/settings", "POST", host=f"groovekeys.localhost:{port}",
                        origin=f"http://groovekeys.localhost:{port}", token=a.token, body={"autostart": True})
    assert status == 200


def test_fixed_port_falls_back_when_taken(monkeypatch):
    import socket
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", 0))
    blocker.listen()
    monkeypatch.setattr(app_mod, "PORT", blocker.getsockname()[1])
    port = [0]
    srv = app_mod.make_server(app_mod.App(preview=True), port)
    try:
        assert port[0] != blocker.getsockname()[1] and port[0] > 0
    finally:
        srv.server_close()
        blocker.close()


def test_wrong_host_is_refused(server):
    _, port = server
    assert request(port, "/", host="evil.example:80")[0] == 403


def test_changes_need_token_and_origin(server):
    a, port = server
    assert request(port, "/api/settings", "POST", body={"autostart": False})[0] == 403
    assert request(port, "/api/settings", "POST", token=a.token, origin="https://evil.example",
                   body={"autostart": False})[0] == 403
    assert a.settings["autostart"] is True
    assert request(port, "/api/settings", "POST", token=a.token, body={"autostart": False})[0] == 200
    assert a.settings["autostart"] is False


def test_only_known_settings_are_kept_and_saved(server, tmp_path):
    a, port = server
    request(port, "/api/settings", "POST", token=a.token, body={"offset": 50, "pattern": "half", "autostart": True})
    assert a.settings == {"autostart": True}                # one mode, sync fixed at 0: old keys dropped
    assert json.loads((tmp_path / "settings.json").read_text()) == {"autostart": True}


def test_bye_schedules_shutdown(server):
    a, port = server
    assert request(port, "/api/bye?token=" + a.token, "POST", body={})[0] == 200
    assert a.bye_at is not None
