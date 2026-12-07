"""Talking to a running groovekeys: commands, the secret key, stale files."""
import json
from multiprocessing.connection import AuthenticationError

import pytest

from groovekeys import ipc
from groovekeys.main import handler_for


class FakeController:
    def __init__(self):
        self.calls = []

    def state(self):
        return {"running": True, "following": True, "bpm": 117.4}

    def shutdown(self):
        self.calls.append("quit")


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setattr(ipc, "RUN_FILE", tmp_path / "running.json")
    c = FakeController()
    s = ipc.Server(handler_for(c))
    s.start()
    yield s, c, tmp_path
    s.close()


def test_commands_reach_the_running_copy(server):
    s, c, _ = server
    r = ipc.find_running()
    assert r is not None
    assert r.call("state") == {"running": True, "following": True, "bpm": 117.4}
    assert r.call("nonsense") == {"error": "unknown command 'nonsense'"}
    assert r.call("quit") == {"ok": True}
    r.close()


def test_wrong_key_is_refused(server):
    s, _, _ = server
    with pytest.raises(AuthenticationError):
        ipc.Remote(s.address, b"x" * 32)
    r = ipc.find_running()                                 # the server keeps working afterwards
    assert r is not None and r.call("ping") == {"ok": True}
    r.close()


def test_run_file_is_removed_on_close(server):
    s, _, tmp_path = server
    assert json.loads((tmp_path / "running.json").read_text())["pid"]
    s.close()
    assert not (tmp_path / "running.json").exists()


def test_stale_run_file_means_nothing_running(tmp_path, monkeypatch):
    monkeypatch.setattr(ipc, "RUN_FILE", tmp_path / "running.json")
    (tmp_path / "running.json").write_text(json.dumps({"address": ["127.0.0.1", 1], "authkey": "00" * 32, "pid": 1}))
    assert ipc.find_running() is None
    (tmp_path / "running.json").write_text("garbage")
    assert ipc.find_running() is None
