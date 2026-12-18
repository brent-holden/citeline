"""Phone remote: the HTTP server, its security checks and the action mapping (headless)."""

import hashlib
import http.client
import json
import socket
import threading
import urllib.error
import urllib.request

import pytest

from teleprompter import qr, remote
from teleprompter.remote import AppRemote, RemoteServer
from teleprompter.script import Script
from tests.loop import pump_until

TOKEN = "s3cret-token_ABCdef12"
STATE = {"running": False, "mode": "speed", "wpm": 140, "progress": 0.25,
         "time_text": "1:30 left", "shown": True, "script_name": "talk.md"}


class FakeController:
    """Records every call and the thread it ran on."""

    def __init__(self):
        self.calls = []
        self.threads = set()
        self.fail = False

    def _record(self, *call):
        self.threads.add(threading.current_thread())
        self.calls.append(call)

    def state(self):
        self.threads.add(threading.current_thread())
        if self.fail:
            raise RuntimeError("boom")
        return dict(STATE)

    def play_pause(self):
        self._record("play_pause")

    def restart(self):
        self._record("restart")

    def faster(self):
        self._record("faster")

    def slower(self):
        self._record("slower")

    def toggle_voice(self):
        self._record("toggle_voice")

    def toggle_prompter(self):
        self._record("toggle_prompter")

    def jump(self, fraction):
        self._record("jump", fraction)

    def load_script(self, text, name):
        self._record("load_script", text, name)


@pytest.fixture
def controller():
    return FakeController()


@pytest.fixture
def server(controller):
    srv = RemoteServer(controller, TOKEN, port=0, host="127.0.0.1")
    srv.start()
    yield srv
    srv.stop()


def _fetch(port, path, method="GET", body=None, token=None, headers=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, data=body)
    if token is not None:
        req.add_header(remote.TOKEN_HEADER, token)
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers), err.read()


def in_thread(fn, pump=True, timeout_ms=8000):
    """Run fn() in a thread (it blocks on the server, which needs the main loop)."""
    box = {}

    def run():
        try:
            box["result"] = fn()
        except BaseException as exc:  # noqa: BLE001 - re-raised below
            box["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    if pump:
        assert pump_until(lambda: not thread.is_alive(), timeout_ms), "request hung"
    else:
        thread.join(timeout_ms / 1000)
    if "error" in box:
        raise box["error"]
    return box["result"]


def fetch(server, path, method="GET", body=None, token=TOKEN, headers=None, pump=True):
    return in_thread(lambda: _fetch(server.port, path, method, body, token, headers), pump)


def post_json(server, path, payload, token=TOKEN):
    body = json.dumps(payload).encode()
    return fetch(server, path, "POST", body, token, {"Content-Type": "application/json"})


# --- security -------------------------------------------------------------------------------

@pytest.mark.parametrize("path", ["/", "/state", "/nope"])
def test_no_token_is_forbidden(server, controller, path):
    status, _, body = fetch(server, path, token=None)
    assert status == 403
    assert json.loads(body) == {"error": "forbidden"}
    assert controller.threads == set()


def test_wrong_token_is_forbidden(server, controller):
    assert fetch(server, "/state", token="nope")[0] == 403
    assert fetch(server, "/?t=nope", token=None)[0] == 403
    assert fetch(server, f"/state?t={TOKEN}x", token=None)[0] == 403
    assert fetch(server, "/state", token="ü-not-ascii")[0] == 403
    status, _, _ = post_json(server, "/action", {"action": "play-pause"}, token="bad")
    assert status == 403
    assert controller.calls == []


def test_empty_server_token_rejects_everything(controller):
    srv = RemoteServer(controller, "", port=0, host="127.0.0.1")
    srv.start()
    try:
        assert fetch(srv, "/state", token="")[0] == 403
        assert fetch(srv, "/?t=", token=None)[0] == 403
    finally:
        srv.stop()


def test_new_token_takes_effect_immediately(server):
    assert fetch(server, "/state")[0] == 200
    server.token = "fresh-token"
    assert fetch(server, "/state")[0] == 403
    assert fetch(server, "/state", token="fresh-token")[0] == 200


# --- page and state ------------------------------------------------------------------------

def test_page_served_with_token_in_url(server, controller):
    status, headers, body = fetch(server, f"/?t={TOKEN}", token=None)
    assert status == 200
    assert headers["Content-Type"].startswith("text/html")
    assert "default-src 'none'" in headers["Content-Security-Policy"]
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["Cache-Control"] == "no-store"
    page = body.decode()
    assert "Send to prompter" in page and remote.TOKEN_HEADER in page
    assert "<script src" not in page and "<link" not in page  # self-contained
    assert "__MAX_SCRIPT_BYTES__" not in page
    assert controller.threads == set()  # the page doesn't touch the app


def test_state_is_json_from_the_main_loop(server, controller):
    status, headers, body = fetch(server, "/state")
    assert status == 200
    assert headers["Content-Type"] == "application/json"
    assert json.loads(body) == STATE
    assert controller.threads == {threading.main_thread()}


def test_unknown_path_and_wrong_method(server):
    assert fetch(server, "/etc/passwd")[0] == 404
    assert fetch(server, "/../remote.py")[0] == 404
    status, headers, _ = fetch(server, "/action")
    assert status == 405 and headers["Allow"] == "POST"
    assert fetch(server, "/state", "POST", b"{}")[0] == 405
    assert fetch(server, "/state", "DELETE")[0] == 405


# --- actions ---------------------------------------------------------------------------------

@pytest.mark.parametrize("action, call", [
    ("play-pause", ("play_pause",)),
    ("restart", ("restart",)),
    ("faster", ("faster",)),
    ("slower", ("slower",)),
    ("toggle-voice", ("toggle_voice",)),
    ("toggle-prompter", ("toggle_prompter",)),
])
def test_each_action_calls_the_controller_on_the_main_loop(server, controller, action, call):
    status, _, body = post_json(server, "/action", {"action": action})
    assert status == 200
    assert controller.calls == [call]
    assert controller.threads == {threading.main_thread()}
    assert json.loads(body) == STATE  # replies with the new state


@pytest.mark.parametrize("fraction, expected", [(0.5, 0.5), (0, 0.0), (1, 1.0), (-3, 0.0), (7.5, 1.0)])
def test_jump_passes_a_clamped_fraction(server, controller, fraction, expected):
    status, _, _ = post_json(server, "/action", {"action": "jump", "fraction": fraction})
    assert status == 200
    assert controller.calls == [("jump", expected)]


@pytest.mark.parametrize("payload", [
    {"action": "jump"},
    {"action": "jump", "fraction": "0.5"},
    {"action": "jump", "fraction": True},
    {"action": "jump", "fraction": None},
])
def test_jump_without_a_number_is_rejected(server, controller, payload):
    assert post_json(server, "/action", payload)[0] == 400
    assert controller.calls == []


@pytest.mark.parametrize("payload", [{"action": "explode"}, {}, {"action": 3}, {"action": "state"}])
def test_unknown_action_is_rejected(server, controller, payload):
    status, _, body = post_json(server, "/action", payload)
    assert status == 400
    assert "action" in json.loads(body)["error"]
    assert controller.calls == []


@pytest.mark.parametrize("body", [b"{not json", b"\xff\xfe", b"", b"[1, 2]", b'"play-pause"'])
def test_bad_json_is_rejected(server, controller, body):
    status, _, _ = fetch(server, "/action", "POST", body)
    assert status == 400
    assert controller.calls == []


def test_missing_content_length_is_rejected(server, controller):
    def raw():
        conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
        conn.putrequest("POST", "/action")
        conn.putheader(remote.TOKEN_HEADER, TOKEN)
        conn.endheaders()
        status = conn.getresponse().status
        conn.close()
        return status

    assert in_thread(raw) == 411
    assert controller.calls == []


# --- script -----------------------------------------------------------------------------------

def test_script_replaces_the_text(server, controller):
    status, _, body = post_json(server, "/script", {"text": "Hello there\nworld", "name": "  Take\n2 "})
    assert status == 200
    assert controller.calls == [("load_script", "Hello there\nworld", "Take 2")]
    assert controller.threads == {threading.main_thread()}
    assert json.loads(body) == STATE


def test_script_name_is_optional_and_bounded(server, controller):
    post_json(server, "/script", {"text": "héllo wörld ✓"})
    post_json(server, "/script", {"text": "x", "name": "n" * 1000})
    assert controller.calls[0] == ("load_script", "héllo wörld ✓", "From phone")
    assert controller.calls[1][2] == "n" * remote.MAX_NAME


@pytest.mark.parametrize("payload", [{}, {"text": ""}, {"text": "   \n"}, {"text": 5},
                                     {"text": "ok", "name": 7}])
def test_bad_script_is_rejected(server, controller, payload):
    assert post_json(server, "/script", payload)[0] == 400
    assert controller.calls == []


def test_oversized_body_is_rejected(server, controller):
    big = json.dumps({"text": "x" * remote.MAX_BODY}).encode()
    status, _, body = fetch(server, "/script", "POST", big)
    assert status == 413
    assert json.loads(body) == {"error": "request too large"}
    assert controller.calls == []


def test_huge_content_length_is_rejected_without_reading(server, controller):
    def raw():
        conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
        conn.putrequest("POST", "/script")
        conn.putheader(remote.TOKEN_HEADER, TOKEN)
        conn.putheader("Content-Length", str(10 ** 9))
        conn.endheaders()
        conn.send(b'{"text": "')  # ... and never the rest
        status = conn.getresponse().status
        conn.close()
        return status

    assert in_thread(raw) == 413
    assert controller.calls == []


def test_forbidden_post_is_rejected_before_parsing(server, controller):
    status, _, _ = fetch(server, "/script", "POST", b'{"text": "hi"}', token="bad")
    assert status == 403
    assert controller.calls == []


# --- failure modes ---------------------------------------------------------------------------

def test_controller_error_is_a_500(server, controller):
    controller.fail = True
    status, _, body = fetch(server, "/state")
    assert status == 500
    assert json.loads(body) == {"error": "internal error"}
    controller.fail = False
    assert fetch(server, "/state")[0] == 200  # still serving


def test_busy_main_loop_times_out_with_503(controller):
    srv = RemoteServer(controller, TOKEN, port=0, host="127.0.0.1", call_timeout=0.2)
    srv.start()
    try:
        status, _, _ = fetch(srv, "/state", pump=False)  # nobody runs the main loop
        assert status == 503
    finally:
        srv.stop()
        pump_until(lambda: False, 50)  # let the late idle callback run


# --- lifecycle and ports -----------------------------------------------------------------------

def _refused(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=2).close()
    except OSError:
        return True
    return False


def test_stop_frees_the_port(controller):
    srv = RemoteServer(controller, TOKEN, port=0, host="127.0.0.1")
    port = srv.start()
    assert srv.running and srv.port == port
    assert fetch(srv, "/state")[0] == 200
    srv.stop()
    assert not srv.running and srv.port is None
    assert _refused(port)
    srv.stop()  # idempotent
    again = RemoteServer(controller, TOKEN, port=port, host="127.0.0.1", tries=1)
    assert again.start() == port  # rebinds straight away
    again.stop()


def test_start_twice_keeps_one_server(server):
    port = server.port
    assert server.start() == port


def _listening_socket():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    return sock


def test_busy_port_falls_back_to_the_next_one(controller):
    blocker = _listening_socket()
    busy = blocker.getsockname()[1]
    srv = RemoteServer(controller, TOKEN, port=busy, host="127.0.0.1")
    try:
        port = srv.start()
        assert port != busy and busy < port < busy + remote.PORT_TRIES
        assert srv.requested_port == busy
        assert fetch(srv, "/state")[0] == 200
    finally:
        srv.stop()
        blocker.close()


def test_no_free_port_raises(controller):
    blocker = _listening_socket()
    busy = blocker.getsockname()[1]
    srv = RemoteServer(controller, TOKEN, port=busy, host="127.0.0.1", tries=1)
    try:
        with pytest.raises(OSError):
            srv.start()
        assert not srv.running
    finally:
        blocker.close()


# --- tokens and links -----------------------------------------------------------------------------

class DictSettings:
    def __init__(self, **values):
        self.values = {"remote_token": "", "scroll_mode": "speed", "default_wpm": 140, **values}
        self.saved = 0

    def get(self, key):
        return self.values[key]

    def set(self, key, value):
        self.values[key] = value

    def save(self):
        self.saved += 1


def test_tokens_are_random_and_url_safe():
    tokens = {remote.new_token() for _ in range(50)}
    assert len(tokens) == 50
    assert all(len(t) >= 20 and all(c.isalnum() or c in "-_" for c in t) for t in tokens)


def test_ensure_token_creates_once():
    settings = DictSettings()
    token = remote.ensure_token(settings)
    assert token and settings.get("remote_token") == token and settings.saved == 1
    assert remote.ensure_token(settings) == token and settings.saved == 1


def test_remote_urls():
    assert remote.remote_urls(8766, "abc", ["192.168.1.5", "10.0.0.2"]) == [
        "http://192.168.1.5:8766/?t=abc", "http://10.0.0.2:8766/?t=abc"]


def test_lan_addresses_are_ipv4_and_not_loopback():
    for ip in remote.lan_addresses():
        socket.inet_aton(ip)
        assert not ip.startswith("127.")


def test_lan_addresses_put_the_home_network_first(monkeypatch):
    monkeypatch.setattr(remote.socket, "getaddrinfo", lambda *a, **k: [
        (0, 0, 0, "", ("127.0.0.1", 0)), (0, 0, 0, "", ("100.90.1.2", 0)),
        (0, 0, 0, "", ("192.168.0.9", 0)), (0, 0, 0, "", ("100.90.1.2", 0))])

    class NoRoute:
        def __init__(self, *a):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def connect(self, addr):
            raise OSError("network unreachable")

    monkeypatch.setattr(remote.socket, "socket", NoRoute)
    assert remote.lan_addresses() == ["192.168.0.9", "100.90.1.2"]


# --- AppRemote against a fake application ---------------------------------------------------------

class FakeSession:
    def __init__(self):
        self.is_running, self.mode, self.wpm = True, "activated", 151.6
        self.jumps = []

    def time_text(self):
        return "2:00 left · 130 wpm"

    def jump_to_fraction(self, fraction):
        self.jumps.append(fraction)


class FakeDropdown:
    def __init__(self):
        self.session = FakeSession()
        self.controller = type("C", (), {"progress_fraction": 0.123456})()
        self.prompt_view = type("V", (), {"script": Script("some words", "talk.md")})()
        self.state = "shown"
        self.calls = []

    def restart(self):
        self.calls.append("restart")

    def change_speed(self, delta):
        self.calls.append(("speed", delta))

    def toggle_voice(self):
        self.calls.append("voice")

    def toggle(self):
        self.calls.append("toggle")


class FakeApp:
    def __init__(self):
        self.settings = DictSettings(scroll_mode="voice", default_wpm=120)
        self.dropdown = None
        self.calls = []

    def remote_prompter(self):
        if self.dropdown is None:
            self.dropdown = FakeDropdown()
        return self.dropdown

    def play_pause(self):
        self.calls.append("play_pause")

    def show_script(self, script):
        self.calls.append(("show_script", script.text, script.name))


def test_app_remote_state_before_anything_is_loaded():
    app = FakeApp()
    assert AppRemote(app).state() == {"running": False, "mode": "voice", "wpm": 120,
                                      "progress": 0.0, "time_text": "", "shown": False,
                                      "script_name": ""}
    assert app.dropdown is None  # polling doesn't create the prompter


def test_app_remote_state_from_the_dropdown():
    app = FakeApp()
    app.remote_prompter()
    assert AppRemote(app).state() == {"running": True, "mode": "activated", "wpm": 152,
                                      "progress": 0.1235, "time_text": "2:00 left · 130 wpm",
                                      "shown": True, "script_name": "talk.md"}


def test_app_remote_maps_actions():
    app = FakeApp()
    ctl = AppRemote(app)
    ctl.play_pause()
    assert app.calls == ["play_pause"] and app.dropdown is not None
    ctl.restart()
    ctl.faster()
    ctl.slower()
    ctl.toggle_voice()
    ctl.toggle_prompter()
    ctl.jump(0.4)
    assert app.dropdown.calls == ["restart", ("speed", 10), ("speed", -10), "voice", "toggle"]
    assert app.dropdown.session.jumps == [0.4]
    ctl.load_script("new words", "Take 3")
    assert app.calls[-1] == ("show_script", "new words", "Take 3")


# --- QR code ---------------------------------------------------------------------------------------

def _digest(modules):
    return hashlib.sha256("\n".join("".join("1" if m else "0" for m in row)
                                    for row in modules).encode()).hexdigest()


def test_qr_matches_reference_encoder():
    # Golden values from python-qrcode (same data, level M, mask 2)
    url = "http://192.168.1.20:8765/?t=Zq3xYb7KpL0wR2sT9vU4mA"
    assert _digest(qr.encode(url, mask=2)) == \
        "49585a8daeab4eff9aa5460c07aa9ecf82d45391c63a0b0c4706a4e0af686cae"
    assert _digest(qr.encode("x" * 150, mask=2)) == \
        "9782fa7f0642d3e6b22295c01fc9e2fe9a0f19d22af2cf7b3964dcb6a932e44e"


def test_qr_sizes_and_finder_patterns():
    assert len(qr.encode("hi")) == 21
    assert len(qr.encode("http://192.168.100.200:65535/?t=" + "A" * 22)) == 33  # version 4
    modules = qr.encode("x" * 213)
    assert len(modules) == 57  # version 10
    finder = [row[:7] for row in modules[:7]]
    assert finder[0] == [True] * 7 and finder[1] == [True] + [False] * 5 + [True]
    with pytest.raises(qr.QRError):
        qr.encode("x" * 214)
