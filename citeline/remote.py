"""Phone remote ("Director mode"): control the prompter from a browser on the LAN.

A tiny HTTP server (standard library only) on a background thread serves one
self-contained page and a JSON API:

  GET  /         the remote page (needs ?t=<token>)
  GET  /state    {running, mode, wpm, progress, time_text, shown, script_name}
  POST /action   {"action": "play-pause"|"restart"|"faster"|"slower"|
                  "toggle-voice"|"toggle-prompter"|"jump", "fraction": 0..1}
  POST /script   {"text": "...", "name": "..."}: replace the script (loaded paused)

Off by default. Every request must carry the secret token (``?t=`` or the
X-Citeline-Token header); anything else gets 403. Request bodies are
capped, nothing is read from disk, and every app action runs on the GTK main
loop (GLib.idle_add) — the HTTP threads never touch widgets.
"""

import hmac
import json
import math
import secrets
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from gi.repository import GLib

from citeline.i18n import _

DEFAULT_PORT = 8765
PORT_TRIES = 10            # busy? try port+1 … port+9
MAX_BODY = 512 * 1024      # bytes; plenty for a script, small enough to be harmless
DRAIN_LIMIT = 4 * MAX_BODY  # oversized bodies up to this are read and discarded
FORBIDDEN_DRAIN_LIMIT = 64 * 1024  # same for requests without the token, but less
MAX_NAME = 120
CALL_TIMEOUT_S = 5.0       # waiting for the main loop to run an action
TOKEN_HEADER = "X-Citeline-Token"
WPM_STEP = 10

ACTIONS = ("play-pause", "restart", "faster", "slower", "toggle-voice", "toggle-prompter", "jump")
# action -> method on the controller
_ACTION_METHODS = {
    "play-pause": "play_pause",
    "restart": "restart",
    "faster": "faster",
    "slower": "slower",
    "toggle-voice": "toggle_voice",
    "toggle-prompter": "toggle_prompter",
}


def new_token() -> str:
    return secrets.token_urlsafe(16)


def ensure_token(settings) -> str:
    """The saved token, creating (and saving) one the first time."""
    token = settings.get("remote_token")
    if not token:
        token = new_token()
        settings.set("remote_token", token)
        settings.save()
    return token


# --- addresses ------------------------------------------------------------------------------

def _is_usable(ip: str) -> bool:
    return not (ip.startswith("127.") or ip.startswith("169.254.") or ip == "0.0.0.0")


def _rank(ip: str) -> int:
    """0: home/office LAN (RFC 1918), 1: carrier-grade NAT/VPN (100.64/10, e.g. Tailscale), 2: other."""
    try:
        a, b = (int(p) for p in ip.split(".")[:2])
    except ValueError:
        return 2
    if a == 10 or (a == 172 and 16 <= b <= 31) or (a == 192 and b == 168):
        return 0
    return 1 if a == 100 and 64 <= b <= 127 else 2


def lan_addresses() -> list[str]:
    """This computer's IPv4 addresses a phone on the same network could reach.

    The primary one comes from connecting a UDP socket towards a private
    address — connect() on UDP only picks a route; nothing is sent. Others come
    from resolving the hostname. LAN (RFC 1918) addresses come first.
    """
    found: list[str] = []
    for target in ("10.255.255.255", "192.168.255.255"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.connect((target, 9))
                found.append(probe.getsockname()[0])
        except OSError:
            pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except (OSError, UnicodeError):
        pass
    unique = list(dict.fromkeys(ip for ip in found if _is_usable(ip)))
    return sorted(unique, key=_rank)


def remote_urls(port: int, token: str, addresses: list[str] | None = None) -> list[str]:
    addresses = lan_addresses() if addresses is None else addresses
    return [f"http://{ip}:{port}/?t={token}" for ip in addresses]


# --- main-loop marshalling --------------------------------------------------------------------

class MainLoopTimeout(Exception):
    pass


def call_on_main(fn, timeout: float = CALL_TIMEOUT_S):
    """Run fn() on the GLib main loop and wait for its result (from another thread)."""
    done = threading.Event()
    box = {}

    def run():
        try:
            box["value"] = fn()
        except Exception as exc:  # handed back to the HTTP thread
            box["error"] = exc
        done.set()
        return GLib.SOURCE_REMOVE

    GLib.idle_add(run)
    if not done.wait(timeout):
        raise MainLoopTimeout()
    if "error" in box:
        raise box["error"]
    return box["value"]


# --- HTTP ----------------------------------------------------------------------------------------

MAX_JSON_DEPTH = 16  # our requests are flat objects


def json_depth(raw: bytes) -> int:
    """Deepest [ / { nesting in a JSON text, ignoring brackets inside strings."""
    depth = deepest = 0
    in_string = escaped = False
    for byte in raw:
        if in_string:
            if escaped:
                escaped = False
            elif byte == 0x5C:      # backslash
                escaped = True
            elif byte == 0x22:      # closing quote
                in_string = False
        elif byte == 0x22:
            in_string = True
        elif byte in (0x5B, 0x7B):  # [ {
            depth += 1
            if depth > deepest:
                deepest = depth
                if deepest > MAX_JSON_DEPTH:
                    return deepest  # no need to scan the rest
        elif byte in (0x5D, 0x7D):  # ] }
            depth -= 1
    return deepest


class _BadRequest(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class _Handler(BaseHTTPRequestHandler):
    server_version = "Citeline"
    sys_version = ""
    timeout = 15  # seconds per connection: slow clients can't hold threads forever

    # The server object carries .remote (the RemoteServer).
    @property
    def remote(self) -> "RemoteServer":
        return self.server.remote

    def log_message(self, format, *args) -> None:  # noqa: A002 - base class signature
        pass  # URLs contain the token: keep them out of logs

    # --- dispatch ----------------------------------------------------------------------

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_PUT(self) -> None:
        self._dispatch("PUT")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")

    def _dispatch(self, method: str) -> None:
        url = urlsplit(self.path)
        if not self._authorised(url.query):
            self.close_connection = True
            self._discard_body(FORBIDDEN_DRAIN_LIMIT)  # so the client sees the 403
            self._send_json(403, {"error": "forbidden"})
            return
        routes = {"/": ("GET", self._page), "/state": ("GET", self._state),
                  "/action": ("POST", self._action), "/script": ("POST", self._script)}
        if url.path not in routes:
            self._send_json(404, {"error": "not found"})
            return
        allowed, handler = routes[url.path]
        if method != allowed:
            self._send_json(405, {"error": "method not allowed"}, {"Allow": allowed})
            return
        try:
            handler()
        except _BadRequest as exc:
            self._send_json(exc.status, {"error": str(exc)})
        except MainLoopTimeout:
            self._send_json(503, {"error": "the app is busy"})
        except Exception as exc:  # a bug in an action: report it, keep serving
            print(f"citeline remote: {type(exc).__name__}: {exc}", file=sys.stderr)
            self._send_json(500, {"error": "internal error"})

    def _authorised(self, query: str) -> bool:
        supplied = self.headers.get(TOKEN_HEADER) or (parse_qs(query).get("t") or [""])[0]
        expected = self.remote.token
        return bool(expected) and hmac.compare_digest(
            supplied.encode("utf-8", "replace"), expected.encode("utf-8"))

    # --- endpoints ------------------------------------------------------------------------

    def _page(self) -> None:
        body = PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'unsafe-inline'; "
                         "style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; "
                         "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self._common_headers()
        self.end_headers()
        self.wfile.write(body)

    def _state(self) -> None:
        self._send_json(200, self._call(self.remote.controller.state))

    def _action(self) -> None:
        data = self._read_json()
        action = data.get("action")
        if action not in ACTIONS:
            raise _BadRequest(400, "unknown action")
        controller = self.remote.controller
        if action == "jump":
            fraction = data.get("fraction")
            if isinstance(fraction, bool) or not isinstance(fraction, (int, float)):
                raise _BadRequest(400, "jump needs a fraction between 0 and 1")
            try:
                fraction = float(fraction)  # a 400-digit int overflows a float
            except OverflowError:
                raise _BadRequest(400, "jump needs a fraction between 0 and 1") from None
            if not math.isfinite(fraction):
                raise _BadRequest(400, "jump needs a fraction between 0 and 1")
            fraction = min(1.0, max(0.0, fraction))

            def run():
                controller.jump(fraction)
                return controller.state()
        else:
            method = getattr(controller, _ACTION_METHODS[action])

            def run():
                method()
                return controller.state()
        self._send_json(200, self._call(run))

    def _script(self) -> None:
        data = self._read_json()
        # Translators: the name of a script sent from the phone remote without one
        text, name = data.get("text"), data.get("name") or _("From phone")
        if not isinstance(text, str) or not text.strip():
            raise _BadRequest(400, "the script is empty")
        if not isinstance(name, str):
            raise _BadRequest(400, "name must be text")
        try:  # JSON can carry lone surrogates ("\ud800"), which GTK can't take
            text.encode("utf-8")
            name.encode("utf-8")
        except UnicodeEncodeError:
            raise _BadRequest(400, "the script isn't valid Unicode") from None
        name = " ".join(name.split())[:MAX_NAME] or _("From phone")
        controller = self.remote.controller

        def run():
            controller.load_script(text, name)
            return controller.state()
        self._send_json(200, self._call(run))

    # --- helpers --------------------------------------------------------------------------

    def _call(self, fn):
        return call_on_main(fn, self.remote.call_timeout)

    def _read_json(self) -> dict:
        length = self.headers.get("Content-Length")
        if length is None:
            self.close_connection = True
            raise _BadRequest(411, "Content-Length required")
        try:
            length = int(length)
        except ValueError:
            self.close_connection = True
            raise _BadRequest(400, "bad Content-Length") from None
        if length < 0 or length > MAX_BODY:
            self.close_connection = True
            # Swallow a moderately oversized body so the client reads our 413
            # instead of a connection reset; anything bigger is just cut off.
            self._discard_body(DRAIN_LIMIT)
            raise _BadRequest(413, "request too large")
        try:
            raw = self.rfile.read(length)
        except TimeoutError:  # Content-Length promised more than the client sent
            self.close_connection = True
            raise _BadRequest(408, "request timed out") from None
        if json_depth(raw) > MAX_JSON_DEPTH:
            # json's C parser recurses on this (small-stacked) worker thread and
            # can overflow the C stack before Python notices: refuse it unparsed.
            raise _BadRequest(400, "invalid JSON")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            # ValueError: bad JSON, or an integer past Python's digit limit;
            # RecursionError: [[[[... nested thousands deep
            raise _BadRequest(400, "invalid JSON") from None
        if not isinstance(data, dict):
            raise _BadRequest(400, "expected a JSON object")
        return data

    def _discard_body(self, limit: int) -> None:
        try:
            remaining = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return
        if remaining > limit:
            return
        while remaining > 0:
            chunk = self.rfile.read(min(remaining, 65536))
            if not chunk:
                break
            remaining -= len(chunk)

    def _common_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")  # the URL holds the token

    def _send_json(self, status: int, payload: dict, headers: dict | None = None) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self._common_headers()
        self.end_headers()
        self.wfile.write(body)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True  # rebind right after stop(); still fails if someone listens


class RemoteServer:
    """The phone-remote HTTP server, driving a controller on the main loop.

    The controller needs: state() -> dict, play_pause(), restart(), faster(),
    slower(), toggle_voice(), toggle_prompter(), jump(fraction),
    load_script(text, name). See AppRemote for the real one.
    """

    def __init__(self, controller, token: str, port: int = DEFAULT_PORT, host: str = "0.0.0.0",
                 tries: int = PORT_TRIES, call_timeout: float = CALL_TIMEOUT_S) -> None:
        self.controller = controller
        self.token = token  # may be replaced while running (New link)
        self.requested_port = port
        self.host = host
        self.tries = tries
        self.call_timeout = call_timeout
        self._httpd: _Server | None = None
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._httpd is not None

    @property
    def port(self) -> int | None:
        return self._httpd.server_address[1] if self._httpd is not None else None

    def start(self) -> int:
        """Listen on the requested port (or one of the next few); returns the port.

        Raises OSError if none is free.
        """
        if self._httpd is not None:
            return self.port
        ports = [0] if self.requested_port == 0 else [
            p for p in range(self.requested_port, self.requested_port + self.tries) if p <= 65535]
        error: OSError | None = None
        for port in ports:
            try:
                httpd = _Server((self.host, port), _Handler)
            except OSError as exc:
                error = exc
                continue
            httpd.remote = self
            self._httpd = httpd
            self._thread = threading.Thread(
                target=httpd.serve_forever, kwargs={"poll_interval": 0.2},
                name="citeline-remote", daemon=True)
            self._thread.start()
            return self.port
        # Translators: shown in Settings as "Couldn't start: …"
        raise OSError(_("no free port in {first}–{last}: {error}").format(
            first=ports[0], last=ports[-1], error=error))

    def stop(self) -> None:
        httpd, self._httpd = self._httpd, None
        if httpd is None:
            return
        httpd.shutdown()
        httpd.server_close()
        if self._thread is not None:
            self._thread.join(2)
            self._thread = None


# --- the app side ---------------------------------------------------------------------------------

class AppRemote:
    """Maps remote actions onto the Application's drop-down prompter (main loop only).

    Talks to the app through a few methods: remote_prompter() (create/get the
    drop-down), play_pause(), show_script(script), and .settings.
    """

    def __init__(self, app) -> None:
        self.app = app

    def _prompter(self):
        return self.app.remote_prompter()

    def state(self) -> dict:
        dropdown = getattr(self.app, "dropdown", None)
        if dropdown is None:
            settings = self.app.settings
            return {"running": False, "mode": settings.get("scroll_mode"),
                    "wpm": int(settings.get("default_wpm")), "progress": 0.0,
                    "time_text": "", "shown": False, "script_name": ""}
        session = dropdown.session
        script = dropdown.prompt_view.script
        return {
            "running": bool(session.is_running),
            "mode": session.mode,
            "wpm": int(round(session.wpm)),
            "progress": round(min(1.0, max(0.0, dropdown.controller.progress_fraction)), 4),
            "time_text": session.time_text(),
            "shown": dropdown.state in ("shown", "showing"),
            "script_name": script.name if script.text.strip() else "",
        }

    def play_pause(self) -> None:
        self._prompter()
        self.app.play_pause()

    def restart(self) -> None:
        self._prompter().restart()

    def faster(self) -> None:
        self._prompter().change_speed(+WPM_STEP)

    def slower(self) -> None:
        self._prompter().change_speed(-WPM_STEP)

    def toggle_voice(self) -> None:
        self._prompter().toggle_voice()

    def toggle_prompter(self) -> None:
        self._prompter().toggle()

    def jump(self, fraction: float) -> None:
        self._prompter().session.jump_to_fraction(fraction)

    def load_script(self, text: str, name: str) -> None:
        from citeline.script import Script
        self.app.show_script(Script(text, name))


# --- the page --------------------------------------------------------------------------------------

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="referrer" content="no-referrer">
<meta name="theme-color" content="#0b0b0f">
<title>Citeline remote</title>
<style>
  :root { color-scheme: dark; --bg:#0b0b0f; --panel:#1c1c22; --fg:#f2f2f5; --dim:#9a9aa6;
          --accent:#ffc94d; --blue:#3584e4; }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  body { margin: 0; background: var(--bg); color: var(--fg);
         font: 16px/1.4 system-ui, -apple-system, "Cantarell", sans-serif;
         padding: max(12px, env(safe-area-inset-top)) 14px 24px; }
  main { max-width: 560px; margin: 0 auto; display: flex; flex-direction: column; gap: 14px; }
  header { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
  h1 { font-size: 18px; margin: 0; font-weight: 700; }
  #name { color: var(--dim); font-size: 14px; overflow: hidden; text-overflow: ellipsis;
          white-space: nowrap; }
  #status { min-height: 1.4em; color: var(--dim); font-size: 14px; }
  #status.err { color: #ff7b72; }
  button { font: inherit; color: var(--fg); background: var(--panel); border: 0;
           border-radius: 16px; padding: 16px 10px; min-height: 64px; cursor: pointer;
           touch-action: manipulation; }
  button:active { filter: brightness(1.4); }
  button.on { background: var(--accent); color: #111; }
  #play { background: var(--blue); font-size: 26px; font-weight: 700; min-height: 96px; }
  #play.running { background: #c01c28; }
  .row { display: grid; gap: 10px; grid-template-columns: 1fr 1fr; }
  .row3 { display: grid; gap: 10px; grid-template-columns: 1fr auto 1fr; align-items: center; }
  .big { font-size: 28px; font-weight: 700; }
  #wpm { min-width: 6.5em; text-align: center; font-size: 20px; font-variant-numeric: tabular-nums; }
  #bar { height: 44px; background: var(--panel); border-radius: 14px; overflow: hidden;
         cursor: pointer; touch-action: manipulation; }
  #fill { height: 100%; width: 0; background: var(--accent); opacity: .8; }
  .meta { display: flex; justify-content: space-between; color: var(--dim); font-size: 14px;
          font-variant-numeric: tabular-nums; }
  textarea { width: 100%; min-height: 180px; background: var(--panel); color: var(--fg);
             border: 1px solid #333; border-radius: 14px; padding: 12px; font: inherit; }
  input { width: 100%; background: var(--panel); color: var(--fg); border: 1px solid #333;
          border-radius: 12px; padding: 10px 12px; font: inherit; }
  h2 { font-size: 15px; margin: 10px 0 0; color: var(--dim); font-weight: 600; }
  #send { background: var(--blue); width: 100%; }
</style>
</head>
<body>
<main>
  <header><h1>Citeline</h1><span id="name"></span></header>
  <div id="status">Connecting…</div>
  <button id="play" data-action="play-pause">Play</button>
  <div class="row3">
    <button class="big" data-action="slower" aria-label="Slower">−</button>
    <div id="wpm">— wpm</div>
    <button class="big" data-action="faster" aria-label="Faster">+</button>
  </div>
  <div class="row">
    <button data-action="restart">⏮ Restart</button>
    <button id="voice" data-action="toggle-voice">🎤 Follow voice</button>
  </div>
  <button id="shown" data-action="toggle-prompter">Show prompter</button>
  <div id="bar" role="slider" aria-label="Position — tap to jump"><div id="fill"></div></div>
  <div class="meta"><span id="pct">0%</span><span id="time"></span></div>
  <h2>Director mode</h2>
  <input id="title" placeholder="Script name (optional)" maxlength="120">
  <textarea id="script" placeholder="Type or paste a script, then send it to the prompter."></textarea>
  <button id="send">Send to prompter</button>
</main>
<script>
"use strict";
const token = new URLSearchParams(location.search).get("t") || "";
const $ = (id) => document.getElementById(id);
let busy = false;

function status(text, err) { const s = $("status"); s.textContent = text; s.className = err ? "err" : ""; }

async function call(path, body) {
  const opts = { headers: { "X-Citeline-Token": token }, cache: "no-store" };
  if (body !== undefined) {
    opts.method = "POST";
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(path, opts);
  if (r.status === 403) throw new Error("This link has expired. Open the new link from Citeline's Settings.");
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || ("Error " + r.status));
  return data;
}

const MAX_BYTES = __MAX_SCRIPT_BYTES__;
const MODES = { speed: "Fixed speed", activated: "While I talk", voice: "Following your voice" };

function render(s) {
  $("play").textContent = s.running ? "Pause" : "Play";
  $("play").classList.toggle("running", s.running);
  $("wpm").textContent = s.mode === "voice" ? "voice" : s.wpm + " wpm";
  $("voice").classList.toggle("on", s.mode === "voice");
  $("shown").textContent = s.shown ? "Hide prompter" : "Show prompter";
  $("fill").style.width = (s.progress * 100).toFixed(1) + "%";
  $("pct").textContent = Math.round(s.progress * 100) + "%";
  $("time").textContent = s.time_text || "";
  $("name").textContent = s.script_name || "";
  status((s.running ? "Running · " : "Paused · ") + (MODES[s.mode] || s.mode));
}

async function poll() {
  if (!busy) {
    try { render(await call("/state")); } catch (e) { status(e.message, true); }
  }
  setTimeout(poll, 1000);
}

async function act(body) {
  busy = true;
  try { render(await call("/action", body)); } catch (e) { status(e.message, true); }
  busy = false;
}

document.querySelectorAll("[data-action]").forEach((b) =>
  b.addEventListener("click", () => act({ action: b.dataset.action })));

$("bar").addEventListener("click", (e) => {
  const r = $("bar").getBoundingClientRect();
  act({ action: "jump", fraction: Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) });
});

$("send").addEventListener("click", async () => {
  const text = $("script").value;
  if (!text.trim()) { status("Type a script first.", true); return; }
  const payload = { text: text, name: $("title").value.trim() };
  if (new Blob([JSON.stringify(payload)]).size > MAX_BYTES) { status("That script is too long to send.", true); return; }
  if (!confirm("Replace the script on the prompter?")) return;
  busy = true;
  try {
    render(await call("/script", payload));
    status("Script sent — paused at the top.");
  } catch (e) { status(e.message, true); }
  busy = false;
});

if (!token) status("This page needs the link from Citeline's Settings.", true);
else poll();
</script>
</body>
</html>
""".replace("__MAX_SCRIPT_BYTES__", str(MAX_BODY))
