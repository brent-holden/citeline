"""Phone remote: the HTTP server, its security checks and the action mapping (headless)."""

import hashlib
import http.client
import json
import socket
import threading
import time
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


# --- attacker's view: methods, paths, tokens ------------------------------------------------------

def _raw_exchange(port, data, read_timeout=10):
    """Send raw bytes on one connection; return everything the server sends until it closes."""
    with socket.create_connection(("127.0.0.1", port), timeout=read_timeout) as sock:
        sock.sendall(data)
        chunks = []
        while True:
            try:
                chunk = sock.recv(65536)
            except (ConnectionResetError, TimeoutError):
                break
            if not chunk:
                break
            chunks.append(chunk)
    return b"".join(chunks)


def raw(server, data, read_timeout=10):
    return in_thread(lambda: _raw_exchange(server.port, data, read_timeout))


def _status(response: bytes) -> int:
    return int(response.split(b" ", 2)[1])


@pytest.mark.parametrize("method", ["HEAD", "OPTIONS", "PATCH", "TRACE", "CONNECT", "PROPFIND"])
@pytest.mark.parametrize("token", [None, TOKEN])
def test_other_methods_never_reach_the_controller(server, controller, method, token):
    status, _, body = fetch(server, "/state", method, token=token)
    assert status == 501  # unsupported: no handler, so no token-gated data either
    assert TOKEN.encode() not in body
    assert controller.threads == set()


def test_put_with_token_is_method_not_allowed(server, controller):
    status, headers, _ = fetch(server, "/action", "PUT", b'{"action": "play-pause"}')
    assert status == 405 and headers["Allow"] == "POST"
    assert controller.calls == []


@pytest.mark.parametrize("path, authorised", [
    ("//state", 200),  # http.server folds leading slashes (open-redirect guard): same endpoint
    ("/state/", 404), ("/STATE", 404), ("/state%00", 404), ("/%2e%2e/state", 404),
    ("/./state", 404), ("/action/../state", 404), ("/state;t=x", 404), ("*", 404),
])
def test_path_tricks_need_the_token_and_match_exactly(server, controller, path, authorised):
    request = f"GET {path} HTTP/1.0\r\n\r\n".encode()
    assert _status(raw(server, request)) == 403
    assert controller.threads == set()
    request = f"GET {path} HTTP/1.0\r\n{remote.TOKEN_HEADER}: {TOKEN}\r\n\r\n".encode()
    assert _status(raw(server, request)) == authorised


def test_absolute_form_request_target_still_checks_the_token(server, controller):
    assert _status(raw(server, b"GET http://evil.example/state HTTP/1.0\r\n\r\n")) == 403
    ok = raw(server, f"GET http://evil.example/state?t={TOKEN} HTTP/1.0\r\n\r\n".encode())
    assert _status(ok) == 200


@pytest.mark.parametrize("query", [
    f"token={TOKEN}",              # wrong parameter name
    f"T={TOKEN}",
    f"t=x&t={TOKEN}",              # only the first t counts
    f"t={TOKEN[:-1]}",             # prefix
    f"t={TOKEN}%00",               # suffix
    f"t=%20{TOKEN}",
    "t=%ff%fe",                    # not UTF-8
    f"t[]={TOKEN}",
])
def test_token_lookalikes_in_the_query_are_forbidden(server, controller, query):
    assert fetch(server, f"/state?{query}", token=None)[0] == 403
    assert controller.threads == set()


def test_header_token_wins_over_the_query(server, controller):
    # a wrong header can't be rescued by a right ?t=, so a stale page can't mix them
    assert fetch(server, f"/state?t={TOKEN}", token="stale")[0] == 403
    assert fetch(server, "/state?t=stale", token=TOKEN)[0] == 200


def test_non_latin1_header_bytes_are_forbidden(server, controller):
    request = b"GET /state HTTP/1.0\r\n" + remote.TOKEN_HEADER.encode() + b": \xff\xfe\x00\r\n\r\n"
    assert _status(raw(server, request)) == 403
    assert controller.threads == set()


def test_token_is_compared_in_constant_time(server, monkeypatch):
    seen = []
    real = remote.hmac.compare_digest

    def spy(a, b):
        seen.append((a, b))
        return real(a, b)

    monkeypatch.setattr(remote.hmac, "compare_digest", spy)
    assert fetch(server, "/state", token="guess")[0] == 403
    assert fetch(server, "/state")[0] == 200
    assert seen == [(b"guess", TOKEN.encode()), (TOKEN.encode(), TOKEN.encode())]


def test_responses_carry_safety_headers_and_no_version(server):
    for path, token in (("/state", None), ("/nope", TOKEN), ("/state", TOKEN)):
        _status_code, headers, _ = fetch(server, path, token=token)
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["Cache-Control"] == "no-store"
        assert headers["Referrer-Policy"] == "no-referrer"
        assert "Python" not in headers["Server"]
        assert "Access-Control-Allow-Origin" not in headers  # no cross-origin reads


def test_token_never_logged(server, controller, capfd):
    fetch(server, f"/state?t={TOKEN}", token=None)
    fetch(server, f"/nope?t={TOKEN}", token=None)
    fetch(server, f"/state?t={TOKEN}x", token=None)
    controller.fail = True
    fetch(server, f"/state?t={TOKEN}", token=None)  # a 500 prints the error, not the URL
    captured = capfd.readouterr()
    assert TOKEN not in captured.err and TOKEN not in captured.out


def test_pipelined_request_after_an_unread_body_is_never_run(server, controller):
    """Bodies the server doesn't read (403/404/405) must not be parsed as the next request."""
    smuggled = (f"POST /action HTTP/1.1\r\n{remote.TOKEN_HEADER}: {TOKEN}\r\n"
                'Content-Length: 25\r\n\r\n{"action": "play-pause"}').encode()
    for path, token in (("/nope", TOKEN), ("/state", TOKEN), ("/action", "bad")):
        head = (f"POST {path} HTTP/1.1\r\nHost: x\r\nConnection: keep-alive\r\n"
                f"{remote.TOKEN_HEADER}: {token}\r\nContent-Length: 0\r\n\r\n").encode()
        response = raw(server, head + smuggled)
        assert response.count(b"HTTP/1.0 ") == 1  # one response, then the server hung up
    pump_until(lambda: False, 100)
    assert controller.calls == []


# --- attacker's view: bodies ---------------------------------------------------------------------

def _post_raw(server, content_length, body=b"", path="/action", token=TOKEN, read_timeout=10):
    head = f"POST {path} HTTP/1.0\r\n{remote.TOKEN_HEADER}: {token}\r\n"
    if content_length is not None:
        head += f"Content-Length: {content_length}\r\n"
    return raw(server, head.encode() + b"\r\n" + body, read_timeout)


@pytest.mark.parametrize("length, status", [("abc", 400), ("1e3", 400), ("5, 5", 400),
                                            ("-1", 413), (str(remote.DRAIN_LIMIT + 1), 413)])
def test_content_length_lies_are_rejected(server, controller, length, status):
    assert _status(_post_raw(server, length, b'{"action": "play-pause"}')) == status
    assert controller.calls == []


def test_content_length_shorter_than_the_body_truncates_it(server, controller):
    body = b'{"action": "play-pause"}'
    assert _status(_post_raw(server, len(body) - 1, body)) == 400  # '{"action": "play-pause"'
    assert controller.calls == []


def test_content_length_longer_than_the_body_times_out(server, controller, monkeypatch, capfd):
    """A client that promises more than it sends is cut off with 408 (it was a confusing 500)."""
    monkeypatch.setattr(remote._Handler, "timeout", 0.5)

    def stall():
        with socket.create_connection(("127.0.0.1", server.port), timeout=10) as sock:
            sock.sendall(f"POST /action HTTP/1.0\r\n{remote.TOKEN_HEADER}: {TOKEN}\r\n"
                         f"Content-Length: 100\r\n\r\n{{\"action\"".encode())
            return sock.recv(65536)  # never send the rest

    assert _status(in_thread(stall)) == 408
    assert controller.calls == []
    assert "TimeoutError" not in capfd.readouterr().err  # not reported as an app bug
    assert fetch(server, "/state")[0] == 200  # still serving


def test_idle_connections_are_dropped(server, monkeypatch):
    """Slowloris: a connection that never finishes its headers doesn't hold a thread forever."""
    monkeypatch.setattr(remote._Handler, "timeout", 0.3)

    def idle():
        with socket.create_connection(("127.0.0.1", server.port), timeout=10) as sock:
            sock.sendall(b"GET /state HTTP/1.0\r\nX-Slow: ")
            return sock.recv(65536)

    assert in_thread(idle) == b""  # the server closed it


def test_forbidden_huge_body_is_not_read(server, controller):
    def run():
        conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
        conn.putrequest("POST", "/script")
        conn.putheader("Content-Length", str(10 ** 9))
        conn.endheaders()
        conn.send(b"x" * 1024)
        status = conn.getresponse().status
        conn.close()
        return status

    assert in_thread(run) == 403
    assert controller.calls == []


@pytest.mark.parametrize("body", [
    b"[" * 100_000 + b"]" * 100_000,                   # nesting deeper than the recursion limit
    b'{"a":' * 50_000 + b"1" + b"}" * 50_000,
    b'{"action": "jump", "fraction": 1' + b"0" * 5000 + b"}",  # past int's digit limit
])
def test_hostile_json_is_a_400_not_a_500(server, controller, body, capfd):
    status, _, reply = fetch(server, "/action", "POST", body)
    assert status == 400 and json.loads(reply)["error"] in ("invalid JSON", "unknown action")
    assert controller.calls == []
    assert "internal" not in capfd.readouterr().err


@pytest.mark.parametrize("fraction", ["NaN", "Infinity", "-Infinity", "1e400", "1" + "0" * 400])
def test_jump_rejects_non_finite_and_overflowing_numbers(server, controller, fraction):
    body = ('{"action": "jump", "fraction": %s}' % fraction).encode()
    assert fetch(server, "/action", "POST", body)[0] == 400
    assert controller.calls == []


@pytest.mark.parametrize("payload", [b'{"text": "a\\ud800b"}', b'{"text": "ok", "name": "\\udfff"}'])
def test_script_with_lone_surrogates_is_rejected(server, controller, payload):
    """JSON can encode text GTK can't hold; it used to fail on the main loop as a 500."""
    status, _, body = fetch(server, "/script", "POST", payload)
    assert status == 400 and "Unicode" in json.loads(body)["error"]
    assert controller.calls == []


def test_utf8_bom_and_non_utf8_bodies(server, controller):
    assert fetch(server, "/action", "POST", b'\xef\xbb\xbf{"action": "faster"}')[0] == 400
    assert fetch(server, "/action", "POST", '{"action": "faster"}'.encode("utf-16"))[0] == 400
    assert controller.calls == []


def test_duplicate_keys_last_one_wins_but_is_still_validated(server, controller):
    body = b'{"action": "faster", "action": "explode"}'
    assert fetch(server, "/action", "POST", body)[0] == 400
    assert controller.calls == []


def test_concurrent_requests_all_run_on_the_main_loop(server, controller):
    results = []

    def many():
        threads = [threading.Thread(target=lambda: results.append(
            _fetch(server.port, "/action", "POST", b'{"action": "faster"}', TOKEN)[0]))
            for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)

    in_thread(many)
    assert results == [200] * 8
    assert controller.calls == [("faster",)] * 8
    assert controller.threads == {threading.main_thread()}


# --- lifecycle --------------------------------------------------------------------------------------

def test_stop_returns_while_a_request_waits_for_the_main_loop(controller):
    srv = RemoteServer(controller, TOKEN, port=0, host="127.0.0.1", call_timeout=2)
    port = srv.start()
    thread = threading.Thread(target=lambda: _fetch(port, "/state", token=TOKEN), daemon=True)
    thread.start()
    time.sleep(0.2)  # the request is now blocked in call_on_main (no loop running)
    started = time.monotonic()
    srv.stop()
    assert time.monotonic() - started < 2
    assert _refused(port)
    thread.join(5)
    pump_until(lambda: False, 50)  # let the late idle callback run


def test_port_range_is_reported_and_capped_at_65535(controller, monkeypatch):
    tried = []

    def busy(address, handler):
        tried.append(address[1])
        raise OSError(98, "Address already in use")

    monkeypatch.setattr(remote, "_Server", busy)
    srv = RemoteServer(controller, TOKEN, port=65530, host="127.0.0.1")
    with pytest.raises(OSError, match="65530–65535"):
        srv.start()
    assert tried == [65530, 65531, 65532, 65533, 65534, 65535]
    assert not srv.running and srv.port is None


def test_call_on_main_returns_values_and_reraises_errors():
    assert in_thread(lambda: remote.call_on_main(lambda: 42)) == 42
    with pytest.raises(KeyError):
        in_thread(lambda: remote.call_on_main(lambda: {}["missing"]))


def test_app_remote_state_clamps_progress_and_hides_empty_scripts():
    app = FakeApp()
    dropdown = app.remote_prompter()
    dropdown.controller.progress_fraction = 1.7
    dropdown.prompt_view.script = Script("   \n", "blank.md")
    dropdown.state = "showing"
    state = AppRemote(app).state()
    assert state["progress"] == 1.0 and state["script_name"] == "" and state["shown"] is True
    dropdown.controller.progress_fraction = -0.2
    dropdown.state = "hiding"
    state = AppRemote(app).state()
    assert state["progress"] == 0.0 and state["shown"] is False


# --- QR: decode what we encode ---------------------------------------------------------------------

_GF_EXP = [0] * 512
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a, b):
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[(_GF_LOG[a] + _GF_LOG[b]) % 255]


_GF_LOG = [0] * 256
for _i in range(255):
    _GF_LOG[_GF_EXP[_i]] = _i


def _read_format(modules):
    """(ec level bits, mask) from the copy around the top-left finder, BCH-checked."""
    bits = 0
    coords = [(8, i) for i in range(6)] + [(8, 7), (8, 8), (7, 8)] + [(14 - i, 8) for i in range(9, 15)]
    for i, (x, y) in enumerate(coords):
        bits |= modules[y][x] << i
    bits ^= 0x5412
    data = bits >> 10
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    assert (data << 10 | rem) == bits, "format bits fail their BCH check"
    return data >> 3, data & 7


def _decode(modules):
    """Independent-ish decoder: unmask, read the zigzag, de-interleave, check RS, parse byte mode."""
    size = len(modules)
    version = (size - 17) // 4
    level, mask = _read_format(modules)
    reference = qr._Matrix(version)
    reference.draw_function_patterns()  # which modules are function patterns
    masks = qr._MASKS
    bits = []
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        upward = (right + 1) & 2 == 0
        for vert in range(size):
            y = size - 1 - vert if upward else vert
            for x in (right, right - 1):
                if not reference.function[y][x]:
                    bits.append(modules[y][x] ^ masks[mask](x, y))
        right -= 2
    ec_len, groups = qr._BLOCKS_M[version]
    sizes = [size_ for count, size_ in groups for _ in range(count)]
    total = sum(sizes) + ec_len * len(sizes)
    words = [int("".join(str(int(b)) for b in bits[i * 8:i * 8 + 8]), 2) for i in range(total)]
    blocks = [[] for _ in sizes]
    k = 0
    for i in range(max(sizes)):
        for b, n in enumerate(sizes):
            if i < n:
                blocks[b].append(words[k])
                k += 1
    for i in range(ec_len):
        for b in range(len(sizes)):
            blocks[b].append(words[k])
            k += 1
    for block in blocks:  # every syndrome of a valid RS codeword is zero
        for j in range(ec_len):
            s = 0
            for w in block:
                s = _gf_mul(s, _GF_EXP[j]) ^ w
            assert s == 0, "Reed-Solomon check failed"
    data = [w for block, n in zip(blocks, sizes) for w in block[:n]]
    stream = "".join(f"{w:08b}" for w in data)
    assert stream[:4] == "0100"  # byte mode
    count_bits = 8 if version < 10 else 16
    length = int(stream[4:4 + count_bits], 2)
    start = 4 + count_bits
    payload = bytes(int(stream[start + 8 * i:start + 8 * i + 8], 2) for i in range(length))
    return level, mask, version, payload


@pytest.mark.parametrize("length", [1, 14, 15, 26, 42, 62, 84, 106, 122, 152, 180, 213])
def test_qr_round_trips_at_every_version(length):
    text = ("http://192.168.1.20:8765/?t=" + "Zq3xYb7KpL0wR2sT9vU4mA" * 10)[:length]
    level, mask, version, payload = _decode(qr.encode(text))
    assert payload == text.encode() and level == 0  # level M
    assert 0 <= mask <= 7
    assert len(qr.encode(text)) == 17 + 4 * version


@pytest.mark.parametrize("mask", range(8))
def test_qr_every_mask_decodes(mask):
    url = "http://10.0.0.7:8766/?t=abcDEF123_-xyz"
    level, got_mask, _version, payload = _decode(qr.encode(url, mask=mask))
    assert (level, got_mask, payload) == (0, mask, url.encode())


def test_qr_utf8_and_bytes_input():
    assert _decode(qr.encode("Grüße 🎤"))[3] == "Grüße 🎤".encode()
    assert qr.encode(b"\x00\xff abc") == qr.encode(bytes([0, 255, 32, 97, 98, 99]))
    assert _decode(qr.encode(b"\x00\xff abc"))[3] == b"\x00\xff abc"


def test_qr_real_remote_link_fits():
    url = remote.remote_urls(65535, remote.new_token(), ["192.168.100.200"])[0]
    assert _decode(qr.encode(url))[3] == url.encode()


def test_json_depth_ignores_brackets_in_strings():
    from teleprompter.remote import json_depth
    assert json_depth(b'{"text": "[pause] [[[[ {{{{ \\" [[[["}') == 1
    assert json_depth(b'{"a": [1, {"b": [2]}]}') == 4
    from teleprompter.remote import MAX_JSON_DEPTH
    assert json_depth(b"[" * 100_000) == MAX_JSON_DEPTH + 1  # stops early
    assert json_depth(b"") == 0


def test_script_full_of_cues_is_accepted(server, controller):
    text = "Hello [pause] " * 5000
    status, _, _ = fetch(server, "/script", "POST", json.dumps({"text": text}).encode())
    assert status == 200
