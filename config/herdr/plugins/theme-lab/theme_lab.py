"""Herdr theme lab: edit theme colors in a browser preview, then save them.

herdr-plugin.toml runs two entrypoints:

    python3 theme_lab.py open   the action: opens the popup pane below
    python3 theme_lab.py ui     the popup: serves the editor on localhost,
                                opens it in the browser, and waits for q or esc

The editor page can try a theme in the running Herdr, undo those tries, or
save. Saving writes [theme] and [theme.custom] to config.toml and closes the
popup. Closing the popup without saving puts back the [theme] tables the
config had when the popup opened; the rest of config.toml is left alone.
"""

import hmac
import json
import os
import re
import secrets
import select
import signal
import stat
import subprocess
import sys
import tempfile
import termios
import threading
import tty
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

try:
    import tomllib
except ImportError:  # Python 3.10 and older: read the theme with the line parser below.
    tomllib = None

ROOT = Path(__file__).resolve().parent
PREFERRED_PORT = 8765
MAX_BODY = 64 * 1024
TOKEN_HEADER = "X-Theme-Lab-Token"
TOKENS = [
    "accent", "panel_bg", "sidebar_bg", "active_row_bg", "selection_bg",
    "surface0", "surface1", "surface_dim", "overlay0", "overlay1", "text",
    "subtext0", "mauve", "green", "yellow", "red", "blue", "teal", "peach",
]
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
RGB = re.compile(r"^rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)$")
NAMED = re.compile(r"^[A-Za-z]+$")
RESET = {"reset", "default", "none", "transparent"}
# A table header: [a.b] or [[a.b]], then only a comment. Rows of a multi-line
# array, such as  ["a", "b"],  are not headers.
KEY_PART = r"""(?:[A-Za-z0-9_-]+|"[^"\n]*"|'[^'\n]*')"""
HEADER = re.compile(rf"""^\s*\[\[?\s*({KEY_PART}(?:\s*\.\s*{KEY_PART})*)\s*\]\]?\s*(?:#.*)?$""")
KEY = re.compile(r"""^\s*["']?([A-Za-z0-9_-]+)["']?\s*=\s*(.*?)\s*$""")
ROOT_THEME_KEY = re.compile(r"""^\s*["']?theme["']?\s*[.=]""")
OWNED_KEYS = {"name", "auto_switch"}
FALLBACK_TERMINAL = {"bg": "#1e1e1e", "fg": "#e6e6e6"}


# --- config.toml -------------------------------------------------------------

def config_path():
    path = os.environ.get("HERDR_CONFIG_PATH") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "herdr", "config.toml"
    )
    return Path(path)


def read_config(path):
    """The text of config.toml, or "" when there is none yet."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def write_config(path, text):
    """Replace config.toml with text in one step.

    config.toml is often a symlink into a dotfiles repo, so this replaces the
    file the link points at and leaves the link alone. The file keeps its mode.
    """
    target = Path(os.path.realpath(path))
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = stat.S_IMODE(target.stat().st_mode)
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
    fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, str(target))
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def table_name(header):
    """The dotted name of a table header, without spaces or quotes: theme.custom."""
    return re.sub(r"""[\s"']""", "", header)


def is_theme_table(header):
    return table_name(header).split(".")[0] == "theme"


def split_theme(text):
    """Split config text into the lines outside [theme] tables and the lines inside.

    Returns (kept, theme, at): at is where the first theme table sat in kept,
    or None. Comments and blank lines just above a non-theme table belong to
    that table, not to the theme table before it.
    """
    kept, theme, at, in_theme = [], [], None, False
    for line in text.splitlines(keepends=True):
        header = HEADER.match(line)
        if header:
            now_theme = is_theme_table(header.group(1))
            if in_theme and not now_theme:
                moved = []
                while theme and (not theme[-1].strip() or theme[-1].lstrip().startswith("#")):
                    moved.insert(0, theme.pop())
                kept += moved
            in_theme = now_theme
            if in_theme and at is None:
                at = len(kept)
        (theme if in_theme else kept).append(line)
    return kept, theme, at


def theme_text(text):
    """The [theme] tables of a config, as text."""
    return "".join(split_theme(text)[1])


def theme_outside_tables(text):
    """True when the root of the config sets theme, as theme.name = ... or theme = {...}.

    The lab only edits [theme] tables, so it cannot change a theme set that way.
    """
    for line in text.splitlines():
        if HEADER.match(line):
            return False
        if ROOT_THEME_KEY.match(line):
            return True
    return False


def with_theme(text, block):
    """Replace every [theme] table in text with block, placed where the first one was."""
    kept, _, at = split_theme(text)
    if at is None:
        at = len(kept)
    head = "".join(kept[:at]).rstrip("\n")
    tail = "".join(kept[at:]).lstrip("\n")
    block = block.strip("\n")
    parts = [p for p in (head, block, tail.rstrip("\n")) if p]
    return "\n\n".join(parts) + "\n"


def untouched_theme_parts(theme):
    """The parts of [theme] tables that the lab does not edit.

    Returns (keys, tables): key lines of [theme] other than name and
    auto_switch, such as dark_name, and the text of subtables other than
    [theme.custom], such as [theme.custom.dark].
    """
    keys, tables, table = [], [], None
    for line in theme.splitlines():
        header = HEADER.match(line)
        if header:
            table = table_name(header.group(1))
            if table not in ("theme", "theme.custom"):
                tables.append(line)
            continue
        if table == "theme":
            key = KEY.match(line)
            if key and key.group(1) not in OWNED_KEYS:
                keys.append(line.strip())
        elif table not in (None, "theme.custom"):
            tables.append(line)
    return keys, "\n".join(tables).strip("\n")


def theme_block(name, custom, keep=""):
    """[theme] and [theme.custom] for name and custom colors.

    keep is the config's current [theme] tables: their other keys and
    subtables, such as dark_name and [theme.custom.dark], are carried over.
    """
    keys, tables = untouched_theme_parts(keep)
    lines = ["[theme]", f'name = "{name}"', "auto_switch = false", *keys]
    if custom:
        lines += ["", "[theme.custom]"]
        lines += [f'{key} = "{custom[key]}"' for key in TOKENS if key in custom]
    if tables:
        lines += ["", tables]
    return "\n".join(lines) + "\n"


def is_color(value):
    if HEX.match(value) or value.lower() in RESET or NAMED.match(value):
        return True
    rgb = RGB.match(value)
    return bool(rgb) and all(int(part) <= 255 for part in rgb.groups())


def validate(payload, names=None):
    """Check a theme sent by the page. names, if given, are the themes Herdr knows."""
    if not isinstance(payload, dict):
        raise ValueError("expected a JSON object")
    name = payload.get("name", "")
    if not isinstance(name, str) or not re.fullmatch(r"[a-z-]+", name):
        raise ValueError(f"bad theme name: {name!r}")
    if names is not None and name not in names:
        raise ValueError(f"unknown theme: {name}")
    colors = payload.get("custom")
    if colors is None:
        colors = {}
    if not isinstance(colors, dict):
        raise ValueError("custom must be an object of colors")
    custom = {}
    for key, value in colors.items():
        if key not in TOKENS:
            raise ValueError(f"unknown color: {key}")
        if not isinstance(value, str) or not is_color(value):
            raise ValueError(f"bad color for {key}: {value!r}")
        custom[key] = value
    return name, custom


def parse_theme_lines(text):
    """Read [theme] and [theme.custom] string keys line by line.

    Used when tomllib is missing or the config is not valid TOML.
    """
    theme, custom, table = {}, {}, None
    for line in theme_text(text).splitlines():
        header = HEADER.match(line)
        if header:
            table = table_name(header.group(1))
            continue
        key = KEY.match(line)
        value = key and re.match(r"""^(["'])(.*?)\1\s*(?:#.*)?$""", key.group(2))
        if not value:
            continue
        if table == "theme":
            theme[key.group(1)] = value.group(2)
        elif table == "theme.custom":
            custom[key.group(1)] = value.group(2)
    theme["custom"] = custom
    return theme


def load_theme(text):
    if tomllib is not None:
        try:
            return tomllib.loads(text).get("theme", {})
        except tomllib.TOMLDecodeError:
            pass
    return parse_theme_lines(text)


def current_theme(text):
    theme = load_theme(text)
    custom = theme.get("custom", {})
    name = theme.get("name", "catppuccin")
    return {
        "name": name if isinstance(name, str) else "catppuccin",
        "custom": {k: v for k, v in custom.items() if k in TOKENS and isinstance(v, str)},
    }


def config_warning(text):
    """A problem with config.toml to show on the page, or None."""
    if theme_outside_tables(text):
        return ("config.toml sets theme outside a [theme] table, so the lab cannot change it. "
                "Move it into a [theme] table, then open the lab again.")
    if tomllib is not None:
        try:
            tomllib.loads(text)
        except tomllib.TOMLDecodeError as err:
            return f"config.toml is not valid TOML ({err}). Trying a theme will fail until it is fixed."
    return None


# --- Herdr -------------------------------------------------------------------

def herdr(*args):
    binary = os.environ.get("HERDR_BIN_PATH") or "herdr"
    try:
        # stdin is the popup's terminal; keep herdr from reading keys meant for the lab.
        proc = subprocess.run([binary, *args], capture_output=True, text=True, timeout=20,
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return 124, f"{binary} {' '.join(args)} timed out"
    except OSError as err:
        return 127, f"could not run {binary}: {err.strerror or err}"
    return proc.returncode, (proc.stdout + proc.stderr).strip()


class Lab:
    """Writes themes to config.toml and remembers what to put back."""

    def __init__(self, path, run=None):
        self.path = path
        self.run = run or herdr
        self.existed = path.exists()
        self.original = theme_text(read_config(path))
        self.tried = False
        self.closed = False
        self.backed_up = False
        self.status = "Waiting for the browser."
        self.done = threading.Event()
        # The server answers requests on threads; write one theme at a time.
        self.lock = threading.Lock()

    def backup(self, text):
        """Copy config.toml, as it was before the lab's first write, to the plugin's state dir."""
        state = os.environ.get("HERDR_PLUGIN_STATE_DIR")
        if self.backed_up or not state or not self.existed:
            return
        try:
            write_config(Path(state) / "config.toml.bak", text)
            self.backed_up = True
        except OSError:
            pass  # A backup is a convenience; the write itself is checked and undoable.

    def put(self, text):
        """Write text to config.toml, or remove a config the lab created and emptied."""
        if not self.existed and not text.strip():
            self.path.unlink(missing_ok=True)
        else:
            write_config(self.path, text)

    def write(self, make_block, after_close=False):
        """Swap the [theme] tables for make_block(current text), check, and reload."""
        with self.lock:
            if self.closed and not after_close:
                return {"ok": False, "message": "The lab has closed. Open it again from Herdr."}
            previous = read_config(self.path)
            if theme_outside_tables(previous):
                return {"ok": False, "message": config_warning(previous)}
            self.backup(previous)
            try:
                self.put(with_theme(previous, make_block(previous)))
            except OSError as err:
                return {"ok": False, "message": f"could not write {self.path}: {err.strerror or err}"}
            code, check = self.run("config", "check")
            if code != 0 or not check.endswith("ok"):
                self.put(previous)
                return {"ok": False, "message": f"config check failed, nothing changed:\n{check}"}
            code, out = self.run("server", "reload-config")
            if code != 0:
                return {"ok": False, "message": f"saved, but reload failed:\n{out}"}
            return {"ok": True, "message": ""}

    def try_theme(self, name, custom):
        result = self.write(lambda text: theme_block(name, custom, theme_text(text)))
        if result["ok"]:
            self.tried = True
            self.status = f"Trying {name} with {len(custom)} custom colors."
            result["message"] = "Applied to Herdr. Close without saving to undo."
        return result

    def undo(self, after_close=False):
        result = self.write(lambda text: self.original, after_close)
        if result["ok"]:
            self.tried = False
            self.status = "Put back the theme from when the lab opened."
            result["message"] = self.status
        return result

    def save(self, name, custom):
        result = self.write(lambda text: theme_block(name, custom, theme_text(text)))
        if result["ok"]:
            self.tried = False
            self.status = "Saved."
            result["message"] = f"Saved to {self.path}. You can close this tab."
            self.done.set()
        return result

    def close(self):
        result = self.undo() if self.tried else {"ok": True}
        result["message"] = "Closed without saving. You can close this tab."
        self.done.set()
        return result

    def finish(self):
        """Stop taking writes, then undo anything tried but not saved. Runs when the popup closes."""
        with self.lock:
            self.closed = True
        if self.tried:
            self.undo(after_close=True)


# --- HTTP --------------------------------------------------------------------

# The page has inline script and style and talks only to this server.
CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
       "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; "
       "frame-ancestors 'none'")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # Another process must not be able to share the port and take the page's requests.
    allow_reuse_port = False

    def handle_error(self, request, client_address):
        pass  # A traceback would scribble over the popup. The page shows request errors.


def make_handler(lab, terminal, port, token, names):
    hosts = {f"localhost:{port}", f"127.0.0.1:{port}"}
    origins = {f"http://{host}" for host in hosts}

    class Handler(BaseHTTPRequestHandler):
        def send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            if ctype.startswith("text/html"):
                self.send_header("Content-Security-Policy", CSP)
            self.end_headers()
            self.wfile.write(data)

        def refuse(self, code, message):
            self.close_connection = True
            self.send(code, {"ok": False, "message": message})

        def allowed(self, need_token):
            # A page on another site can point its own name at 127.0.0.1 (DNS
            # rebinding); its requests still carry that name in Host.
            if self.headers.get("Host", "") not in hosts:
                self.refuse(403, "bad host")
                return False
            given = self.headers.get(TOKEN_HEADER, "")
            if need_token and not hmac.compare_digest(given.encode(), token.encode()):
                self.refuse(403, "bad or missing token. Open the link shown in the Herdr popup.")
                return False
            return True

        def do_GET(self):
            path = urlsplit(self.path).path
            if not self.allowed(need_token=path.startswith("/api/")):
                return
            try:
                if path in ("/", "/index.html"):
                    self.send(200, (ROOT / "index.html").read_bytes(), "text/html; charset=utf-8")
                elif path == "/api/init":
                    text = read_config(lab.path)
                    self.send(200, {
                        "palettes": json.loads((ROOT / "palettes.json").read_text()),
                        "current": current_theme(text),
                        "terminal": terminal,
                        "warning": config_warning(text),
                    })
                else:
                    self.send(404, {"error": "not found"})
            except Exception as err:  # show any failure on the page
                self.send(500, {"ok": False, "message": f"{type(err).__name__}: {err}"})

        def do_POST(self):
            # Refuse requests that other sites open in the browser send here.
            if self.headers.get("Origin", "") not in origins:
                return self.refuse(403, "bad origin")
            if not self.allowed(need_token=True):
                return
            try:
                length = int(self.headers.get("Content-Length", 0))
            except ValueError:
                length = -1
            if length < 0:
                return self.refuse(400, "bad Content-Length")
            if length > MAX_BODY:
                return self.refuse(413, "request too large")
            try:
                payload = json.loads(self.rfile.read(length) or b"{}")
                path = urlsplit(self.path).path
                if path == "/api/try":
                    self.send(200, lab.try_theme(*validate(payload, names)))
                elif path == "/api/undo":
                    self.send(200, lab.undo())
                elif path == "/api/save":
                    self.send(200, lab.save(*validate(payload, names)))
                elif path == "/api/close":
                    self.send(200, lab.close())
                else:
                    self.send(404, {"ok": False, "message": "not found"})
            except ValueError as err:  # bad JSON or a bad theme
                self.send(400, {"ok": False, "message": str(err)})
            except Exception as err:  # show any other failure on the page
                self.send(500, {"ok": False, "message": f"{type(err).__name__}: {err}"})

        def log_message(self, fmt, *args):
            pass

    return Handler


def serve(lab, terminal, token, port=PREFERRED_PORT):
    """Start the editor's server on 127.0.0.1. Returns (server, url).

    The preferred port keeps the page's saved preview settings between runs;
    any free port is the fallback.
    """
    server = None
    for candidate in dict.fromkeys((port, 0)):
        try:
            server = Server(("127.0.0.1", candidate), BaseHTTPRequestHandler)
            break
        except OSError:
            continue
    if server is None:
        raise OSError("could not start the editor's web server on 127.0.0.1")
    port = server.server_address[1]
    names = set(json.loads((ROOT / "palettes.json").read_text()))
    server.RequestHandlerClass = make_handler(lab, terminal, port, token, names)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
    return server, f"http://127.0.0.1:{port}/#token={token}"


# --- Popup -------------------------------------------------------------------

def parse_osc_color(reply, code):
    """Read #rrggbb out of an OSC 10/11 reply such as ESC]11;rgb:1717/1717/1717."""
    match = re.search(rf"\]{code};rgb:([0-9a-fA-F]+)/([0-9a-fA-F]+)/([0-9a-fA-F]+)", reply)
    if not match:
        return None
    return "#" + "".join(part[:2].rjust(2, "0") for part in match.groups()).lower()


def terminal_colors(fd):
    """Ask the terminal for its text and background colors. fd must be in raw mode."""
    os.write(fd, b"\033]10;?\033\\\033]11;?\033\\")
    reply = ""
    while "]11;" not in reply or not reply.endswith(("\033\\", "\007")):
        ready, _, _ = select.select([fd], [], [], 0.4)
        if not ready:
            break
        chunk = os.read(fd, 256)
        if not chunk:
            break
        reply += chunk.decode(errors="replace")
    return {
        "fg": parse_osc_color(reply, 10) or FALLBACK_TERMINAL["fg"],
        "bg": parse_osc_color(reply, 11) or FALLBACK_TERMINAL["bg"],
    }


def can_open_browser(platform, env):
    """False on Linux without a display, where webbrowser would run a text browser in the popup."""
    if platform.startswith("linux"):
        return bool(env.get("DISPLAY") or env.get("WAYLAND_DISPLAY") or env.get("BROWSER"))
    return True


def open_browser(url):
    if not can_open_browser(sys.platform, os.environ):
        return False
    try:
        return webbrowser.open(url)
    except Exception:
        return False


def draw(url, lab, opened=True):
    lines = [
        "\033[1mHerdr theme lab\033[0m",
        "",
        f"Editor: \033[4m{url}\033[0m",
        "It opened in your browser." if opened else "Open that link in your browser.",
        "",
        lab.status,
        "",
        "\033[2mq or esc: close. Anything tried but not saved is undone.\033[0m",
    ]
    sys.stdout.write("\033[2J\033[H" + "\r\n".join("  " + line for line in lines))
    sys.stdout.flush()


def wait_for_close(fd, lab, redraw):
    """Wait until the page saves or closes, a close key, or the terminal goes away."""
    shown = None
    while not lab.done.is_set():
        if shown != lab.status:
            redraw()
            shown = lab.status
        ready, _, _ = select.select([fd], [], [], 0.2)
        if not ready:
            continue
        keys = os.read(fd, 64)
        if not keys:  # the pane's terminal closed
            return
        # A lone esc closes; esc followed by more bytes is an arrow key or similar.
        if keys == b"\x1b" or keys[:1] in (b"q", b"Q", b"\x03"):
            return


def ui():
    fd = sys.stdin.fileno()
    if not os.isatty(fd):
        sys.exit("theme-lab: the ui entrypoint needs a terminal. Run the bradleyoesch.theme-lab.open action in Herdr.")
    lab = Lab(config_path())
    saved_tty = termios.tcgetattr(fd)
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: sys.exit(0))
    server = None
    try:
        tty.setraw(fd)
        sys.stdout.write("\033[?25l")
        terminal = terminal_colors(fd)
        server, url = serve(lab, terminal, secrets.token_urlsafe(12))
        opened = open_browser(url)
        wait_for_close(fd, lab, lambda: draw(url, lab, opened))
    finally:
        # Finish the cleanup even if Herdr signals again while closing the pane.
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(sig, signal.SIG_IGN)
        if server:
            server.shutdown()
            server.server_close()
        lab.finish()
        try:
            sys.stdout.write("\033[?25h")
            sys.stdout.flush()
            termios.tcsetattr(fd, termios.TCSADRAIN, saved_tty)
        except (OSError, termios.error):
            pass  # the terminal is already gone


def open_popup():
    code, out = herdr(
        "plugin", "pane", "open",
        "--plugin", os.environ.get("HERDR_PLUGIN_ID", "bradleyoesch.theme-lab"),
        "--entrypoint", "ui",
    )
    if code != 0:
        if "ui_busy" in out:
            sys.exit("theme-lab: close the open Herdr popup or dialog, then try again.")
        sys.exit(f"theme-lab: could not open the popup: {out or f'exit code {code}'}")


def main(argv):
    commands = {"open": open_popup, "ui": ui}
    if len(argv) != 2 or argv[1] not in commands:
        sys.exit("usage: theme_lab.py open|ui")
    try:
        commands[argv[1]]()
    except KeyboardInterrupt:
        sys.exit(130)
    except OSError as err:
        sys.exit(f"theme-lab: {err}")


if __name__ == "__main__":
    main(sys.argv)
