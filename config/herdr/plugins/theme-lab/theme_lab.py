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

import json
import os
import re
import select
import signal
import subprocess
import sys
import termios
import threading
import tomllib
import tty
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PREFERRED_PORT = 8765
TOKENS = [
    "accent", "panel_bg", "sidebar_bg", "active_row_bg", "selection_bg",
    "surface0", "surface1", "surface_dim", "overlay0", "overlay1", "text",
    "subtext0", "mauve", "green", "yellow", "red", "blue", "teal", "peach",
]
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
RESET = {"reset", "default", "none", "transparent"}
HEADER = re.compile(r"^\s*\[\[?\s*([^\]]+?)\s*\]")
FALLBACK_TERMINAL = {"bg": "#1e1e1e", "fg": "#e6e6e6"}


# --- config.toml -------------------------------------------------------------

def config_path():
    path = os.environ.get("HERDR_CONFIG_PATH") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "herdr", "config.toml"
    )
    return Path(path)


def is_theme_table(header):
    return header.split(".")[0].strip().strip('"') == "theme"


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


def theme_block(name, custom):
    lines = ["[theme]", f'name = "{name}"', "auto_switch = false"]
    if custom:
        lines += ["", "[theme.custom]"]
        lines += [f'{key} = "{custom[key]}"' for key in TOKENS if key in custom]
    return "\n".join(lines) + "\n"


def validate(payload):
    name = payload.get("name", "")
    if not re.fullmatch(r"[a-z-]+", name):
        raise ValueError(f"bad theme name: {name!r}")
    custom = {}
    for key, value in (payload.get("custom") or {}).items():
        if key not in TOKENS:
            raise ValueError(f"unknown color: {key}")
        if not (HEX.match(value) or value.lower() in RESET):
            raise ValueError(f"bad color for {key}: {value!r}")
        custom[key] = value
    return name, custom


def current_theme(text):
    theme = tomllib.loads(text).get("theme", {})
    return {"name": theme.get("name", "catppuccin"), "custom": theme.get("custom", {})}


# --- Herdr -------------------------------------------------------------------

def herdr(*args):
    binary = os.environ.get("HERDR_BIN_PATH", "herdr")
    proc = subprocess.run([binary, *args], capture_output=True, text=True, timeout=20)
    return proc.returncode, (proc.stdout + proc.stderr).strip()


class Lab:
    """Writes themes to config.toml and remembers what to put back."""

    def __init__(self, path):
        self.path = path
        self.original = theme_text(path.read_text())
        self.tried = False
        self.status = "Waiting for the browser."
        self.done = threading.Event()

    def write(self, block):
        previous = self.path.read_text()
        self.path.write_text(with_theme(previous, block))
        code, check = herdr("config", "check")
        if code != 0 or not check.endswith("ok"):
            self.path.write_text(previous)
            return {"ok": False, "message": f"config check failed, nothing changed:\n{check}"}
        code, out = herdr("server", "reload-config")
        if code != 0:
            return {"ok": False, "message": f"saved, but reload failed:\n{out}"}
        return {"ok": True, "message": ""}

    def try_theme(self, name, custom):
        result = self.write(theme_block(name, custom))
        if result["ok"]:
            self.tried = True
            self.status = f"Trying {name} with {len(custom)} custom colors."
            result["message"] = "Applied to Herdr. Close without saving to undo."
        return result

    def undo(self):
        result = self.write(self.original)
        if result["ok"]:
            self.tried = False
            self.status = "Put back the theme from when the lab opened."
            result["message"] = self.status
        return result

    def save(self, name, custom):
        result = self.write(theme_block(name, custom))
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


# --- HTTP --------------------------------------------------------------------

def make_handler(lab, terminal, port):
    origins = {f"http://localhost:{port}", f"http://127.0.0.1:{port}"}

    class Handler(BaseHTTPRequestHandler):
        def send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self.send(200, (ROOT / "index.html").read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/api/init":
                self.send(200, {
                    "palettes": json.loads((ROOT / "palettes.json").read_text()),
                    "current": current_theme(lab.path.read_text()),
                    "terminal": terminal,
                })
            else:
                self.send(404, {"error": "not found"})

        def do_POST(self):
            # Refuse requests that other sites open in the browser send here.
            if self.headers.get("Origin", "") not in origins:
                return self.send(403, {"ok": False, "message": "bad origin"})
            try:
                length = int(self.headers.get("Content-Length", 0))
                payload = json.loads(self.rfile.read(length) or b"{}")
                if self.path == "/api/try":
                    self.send(200, lab.try_theme(*validate(payload)))
                elif self.path == "/api/undo":
                    self.send(200, lab.undo())
                elif self.path == "/api/save":
                    self.send(200, lab.save(*validate(payload)))
                elif self.path == "/api/close":
                    self.send(200, lab.close())
                else:
                    self.send(404, {"ok": False, "message": "not found"})
            except Exception as err:  # show any failure on the page
                self.send(400, {"ok": False, "message": str(err)})

        def log_message(self, fmt, *args):
            pass

    return Handler


def serve(lab, terminal):
    for port in (PREFERRED_PORT, 0):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", port), None)
            break
        except OSError:
            continue
    port = server.server_address[1]
    server.RequestHandlerClass = make_handler(lab, terminal, port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://localhost:{port}/"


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
        reply += os.read(fd, 256).decode(errors="replace")
    return {
        "fg": parse_osc_color(reply, 10) or FALLBACK_TERMINAL["fg"],
        "bg": parse_osc_color(reply, 11) or FALLBACK_TERMINAL["bg"],
    }


def draw(url, lab):
    lines = [
        "\033[1mHerdr theme lab\033[0m",
        "",
        f"Editor: \033[4m{url}\033[0m",
        "It opened in your browser.",
        "",
        lab.status,
        "",
        "\033[2mq or esc: close. Anything tried but not saved is undone.\033[0m",
    ]
    sys.stdout.write("\033[2J\033[H" + "\r\n".join("  " + line for line in lines))
    sys.stdout.flush()


def ui():
    lab = Lab(config_path())
    fd = sys.stdin.fileno()
    saved_tty = termios.tcgetattr(fd)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    signal.signal(signal.SIGHUP, lambda *_: sys.exit(0))
    server = None
    try:
        tty.setraw(fd)
        sys.stdout.write("\033[?25l")
        terminal = terminal_colors(fd)
        server, url = serve(lab, terminal)
        webbrowser.open(url)
        shown = None
        while not lab.done.is_set():
            if shown != lab.status:
                draw(url, lab)
                shown = lab.status
            ready, _, _ = select.select([fd], [], [], 0.2)
            if not ready:
                continue
            keys = os.read(fd, 64)
            # A lone esc closes; esc followed by more bytes is an arrow key or similar.
            if keys in (b"q", b"Q", b"\x03", b"\x1b"):
                break
    finally:
        if lab.tried:
            lab.undo()
        if server:
            server.shutdown()
        sys.stdout.write("\033[?25h")
        termios.tcsetattr(fd, termios.TCSADRAIN, saved_tty)


def open_popup():
    code, out = herdr(
        "plugin", "pane", "open",
        "--plugin", os.environ.get("HERDR_PLUGIN_ID", "theme-lab"),
        "--entrypoint", "ui",
    )
    if code != 0:
        sys.exit(out)


if __name__ == "__main__":
    {"open": open_popup, "ui": ui}[sys.argv[1]]()
