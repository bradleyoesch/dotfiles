"""Open a path in your editor: path, path:line:col, or a file:// or zed://file URL.

Usage: open-in TARGET             (relative paths resolve against the cwd)
Env:   OPEN_IN_DRYRUN=1           print the command instead of running it;
                                  a file path appends the command there instead
Errors go to stderr, and also to a herdr notification when herdr runs it.
The editor comes from `editor` (or `editor_command`) in the plugin's config.toml.
The file opens in the project of its git root, so each git worktree stays its own project.
"""
import functools
import json
import os
import re
import shlex
import socket
import string
import subprocess
import sys
import tempfile
import urllib.parse

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    try:
        import tomli as tomllib
    except ModuleNotFoundError:
        tomllib = None

# argv templates. {root} is the file's git root (the argument is dropped outside a repo),
# {location} is file[:line:col], and {file}, {line} and {col} are available separately.
EDITORS = {
    "zed": ["zed", "{root}", "{location}"],
    "sublime": ["subl", "{location}"],
    "vscode": ["code", "{root}", "--goto", "{location}"],
    "cursor": ["cursor", "{root}", "--goto", "{location}"],
}
ALIASES = {"subl": "sublime", "code": "vscode"}
DEFAULT_EDITOR = "zed"
EDITOR_SETTINGS = {"editor", "editor_command"}
PLACEHOLDERS = {"root", "file", "line", "col", "location"}
EDITOR_TIMEOUT = 15  # seconds; editor CLIs hand the file to the app and exit
GIT_TIMEOUT = 5
HERDR_TIMEOUT = 5


def check_template(template):
    """Reject placeholders build_command cannot fill, so a typo fails at load, not on click."""
    for arg in template:
        try:
            fields = [f for _, f, _, _ in string.Formatter().parse(arg) if f is not None]
        except ValueError as err:
            raise ValueError(f"open-in: editor_command argument {arg!r}: {err}") from None
        bad = [f for f in fields if f not in PLACEHOLDERS]
        if bad:
            known = ", ".join("{%s}" % p for p in sorted(PLACEHOLDERS))
            raise ValueError(f"open-in: editor_command argument {arg!r} uses {{{bad[0]}}}; use {known}")


def editor_from_settings(data):
    """The argv template for the `editor` / `editor_command` settings."""
    custom = data.get("editor_command")
    if custom is not None:
        if not isinstance(custom, list) or not custom or not all(isinstance(a, str) for a in custom):
            raise ValueError("open-in: editor_command must be a non-empty list of strings")
        check_template(custom)
        return list(custom)
    name = data.get("editor", DEFAULT_EDITOR)
    name = ALIASES.get(name, name)
    if name not in EDITORS:
        known = ", ".join(sorted(EDITORS) + sorted(ALIASES))
        raise ValueError(f"open-in: editor must be one of {known} (or set editor_command), not {name!r}")
    return list(EDITORS[name])


def read_settings():
    """The plugin's config.toml, from the config dir herdr sets or the default place.

    Bad TOML is a ValueError naming the file. Without tomllib (Python < 3.11) or
    the tomli package, the file is ignored with a warning, so the defaults still work.
    """
    d = os.environ.get("HERDR_PLUGIN_CONFIG_DIR") or os.path.expanduser("~/.config/herdr/plugins/config/bradleyoesch.open-in")
    path = os.path.join(d, "config.toml")
    if not os.path.exists(path):
        return {}
    if tomllib is None:
        print(f"open-in: ignoring {path}: reading it needs Python 3.11 or newer, or the tomli package", file=sys.stderr)
        return {}
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except (OSError, ValueError) as err:  # tomllib.TOMLDecodeError is a ValueError
        raise ValueError(f"open-in: {path}: {err}") from None


BRACKETS = {"(": ")", "<": ">", "[": "]"}


def strip_punctuation(t):
    """Drop quotes and punctuation around a target, keeping balanced brackets: logs(1)."""
    while True:
        before = t
        t = t.strip().strip("`'\",;")
        for o, c in BRACKETS.items():
            if t.startswith(o) and (t.count(o) > t.count(c) or _wraps(t, o, c)):
                t = t[1:]
                if t.endswith(c) and t.count(c) > t.count(o):
                    t = t[:-1]
            elif t.endswith(c) and t.count(c) > t.count(o):
                t = t[:-1]
        if t == before:
            return t


def _wraps(t, o, c):
    """True if the bracket opening t closes at its very end: (a.rs), not (a)(b)."""
    depth = 0
    for i, ch in enumerate(t):
        depth += (ch == o) - (ch == c)
        if depth == 0:
            return i == len(t) - 1
    return False


def parse(target, cwd):
    """(absolute path, line, col) for a target. Raises ValueError for a URL it cannot open."""
    t = strip_punctuation(target)
    if re.match(r"^(file|zed)://", t):
        u = urllib.parse.urlsplit(t)
        t = urllib.parse.unquote(u.path)
        if u.scheme == "zed" and u.netloc not in ("file", ""):
            raise ValueError(f"open-in: unsupported zed:// url: {target}")
        m = re.match(r"L([0-9]+)(?:C([0-9]+))?", u.fragment)
        if m:
            t += f":{m.group(1)}:{m.group(2) or 1}"
    # Peel off :line[:col].
    m = re.match(r"^(.*?)(?::([0-9]+))?(?::([0-9]+))?$", t, re.DOTALL)
    t, line, col = m.group(1), m.group(2), m.group(3)
    path = os.path.expanduser(t)
    if not os.path.isabs(path):
        path = os.path.join(cwd, path)
    return os.path.normpath(path), line, col


def resolve(target, cwd):
    """Like parse, but a relative path missing under cwd is retried under cwd's git root
    (agents cite paths relative to the repo root). Returns (path, line, col) or None.
    An empty target is None, not the working directory."""
    if not strip_punctuation(target):
        return None
    path, line, col = parse(target, cwd)
    if not os.path.exists(path):
        root = git_root(cwd) if os.path.isdir(cwd) else None
        if root and not os.path.isabs(target.strip().lstrip("`'\"(<")):
            alt, *_ = parse(target, root)
            if os.path.exists(alt):
                path = alt
    return (path, line, col) if os.path.exists(path) else None


@functools.lru_cache(maxsize=None)
def git_root(path):
    """The git root above path, or None (also when git is missing or hangs).

    Cached: the overlay resolves every token on screen against the same cwd.
    """
    d = path if os.path.isdir(path) else os.path.dirname(path)
    try:
        r = subprocess.run(
            ["git", "-C", d, "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, timeout=GIT_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def build_command(template, path, line=None, col=None, root=None):
    location = path + (f":{line}:{col or 1}" if line else "")
    values = {"file": path, "line": line or "1", "col": col or "1", "location": location, "root": root or ""}
    out = []
    for arg in template:
        if arg == "{root}" and not root:
            continue
        out.append(arg.format(**values))
    return out


def open_in_editor(path, line=None, col=None, template=None):
    template = template or editor_from_settings({})
    cmd = build_command(template, path, line, col, git_root(path))
    dry = os.environ.get("OPEN_IN_DRYRUN")
    if dry:
        line = " ".join(shlex.quote(a) for a in cmd)
        if dry == "1":
            print(line)
        else:  # a file path: the hint overlay has no visible stdout
            with open(dry, "a") as f:
                f.write(line + "\n")
        return
    # An argv list, never a shell: a clicked URL cannot inject a command. Output goes
    # to a file, not a pipe, so an app the CLI leaves running cannot hold us open.
    with tempfile.TemporaryFile("w+") as out:
        try:
            r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=out, timeout=EDITOR_TIMEOUT)
        except FileNotFoundError:
            raise OSError(f"{cmd[0]!r} is not on PATH") from None
        except subprocess.TimeoutExpired:
            raise OSError(f"{cmd[0]!r} did not finish in {EDITOR_TIMEOUT}s") from None
        if r.returncode != 0:
            out.seek(0)
            detail = out.read().strip().splitlines()
            raise OSError(f"{cmd[0]!r} exited with status {r.returncode}" + (f": {detail[-1]}" if detail else ""))


class HerdrError(Exception):
    pass


def herdr_request(method, params, timeout=None):
    """Send one request over herdr's socket API and return its result."""
    path = os.environ.get("HERDR_SOCKET_PATH")
    if not path:
        raise HerdrError(f"{method}: HERDR_SOCKET_PATH is not set (run this from herdr)")
    buf = b""
    try:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(HERDR_TIMEOUT if timeout is None else timeout)
            sock.connect(path)
            request = {"id": "open-in", "method": method, "params": params}
            sock.sendall((json.dumps(request) + "\n").encode())
            while not buf.endswith(b"\n"):
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf += chunk
        response = json.loads(buf)
    except socket.timeout:
        raise HerdrError(f"{method}: herdr did not answer") from None
    except OSError as err:
        raise HerdrError(f"{method}: cannot reach herdr: {err}") from None
    except ValueError:
        raise HerdrError(f"{method}: bad reply from herdr: {buf[:80]!r}") from None
    if not isinstance(response, dict):
        raise HerdrError(f"{method}: bad reply from herdr: {buf[:80]!r}")
    if "error" in response:
        err = response["error"]
        raise HerdrError(f"{method}: {err.get('message') if isinstance(err, dict) else err}")
    return response.get("result")


def notify(message):
    """Show message as a herdr notification. Best effort: never raises."""
    try:
        herdr_request("notification.show", {"title": "open-in", "body": message[:240]}, timeout=2)
    except Exception:
        pass


def fail(message):
    """Exit with message on stderr, and as a notification when herdr runs this (a link click)."""
    if os.environ.get("HERDR_PLUGIN_ID"):
        notify(message)
    sys.exit(message)


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    target = sys.argv[1]
    if not strip_punctuation(target):
        fail("open-in: no target: give a path or a file:// URL")
    try:
        template = editor_from_settings(read_settings())
        found = resolve(target, os.getcwd())
        if not found:
            fail(f"open-in: no such file: {target}")
        open_in_editor(*found, template=template)
    except (ValueError, OSError) as err:
        fail(str(err))


if __name__ == "__main__":
    main()
