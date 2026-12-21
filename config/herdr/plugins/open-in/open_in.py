"""Open a path in your editor: path, path:line:col, or a file:// or zed://file URL.

Usage: open-in TARGET             (relative paths resolve against the cwd)
Env:   OPEN_IN_DRYRUN=1           print the command instead of running it;
                                  a file path appends the command there instead
The editor comes from `editor` (or `editor_command`) in the plugin's config.toml.
The file opens in the project of its git root, so each git worktree stays its own project.
"""
import os
import re
import subprocess
import sys
import urllib.parse

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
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


def editor_from_settings(data):
    """The argv template for the `editor` / `editor_command` settings."""
    custom = data.get("editor_command")
    if custom is not None:
        if not isinstance(custom, list) or not custom or not all(isinstance(a, str) for a in custom):
            raise ValueError("open-in: editor_command must be a non-empty list of strings")
        return list(custom)
    name = data.get("editor", DEFAULT_EDITOR)
    name = ALIASES.get(name, name)
    if name not in EDITORS:
        known = ", ".join(sorted(EDITORS) + sorted(ALIASES))
        raise ValueError(f"open-in: editor must be one of {known} (or set editor_command), not {name!r}")
    return list(EDITORS[name])


def read_settings():
    """The plugin's config.toml, from the config dir herdr sets or the default place."""
    d = os.environ.get("HERDR_PLUGIN_CONFIG_DIR") or os.path.expanduser("~/.config/herdr/plugins/config/open-in")
    path = os.path.join(d, "config.toml")
    if tomllib is None or not os.path.exists(path):
        return {}
    with open(path, "rb") as f:
        return tomllib.load(f)


def parse(target, cwd):
    t = target.strip().strip("`'\"()<>[],;")
    if re.match(r"^(file|zed)://", t):
        u = urllib.parse.urlsplit(t)
        t = urllib.parse.unquote(u.path)
        if u.scheme == "zed" and u.netloc not in ("file", ""):
            sys.exit(f"unsupported zed:// url: {target}")
        if u.fragment and (m := re.match(r"L(\d+)(?:C(\d+))?", u.fragment)):
            t += f":{m.group(1)}:{m.group(2) or 1}"
    # Peel off :line[:col].
    m = re.match(r"^(.*?)(?::(\d+))?(?::(\d+))?$", t)
    t, line, col = m.group(1), m.group(2), m.group(3)
    path = os.path.expanduser(t)
    if not os.path.isabs(path):
        path = os.path.join(cwd, path)
    return os.path.normpath(path), line, col


def resolve(target, cwd):
    """Like parse, but a relative path missing under cwd is retried under cwd's git root
    (agents cite paths relative to the repo root). Returns (path, line, col) or None."""
    path, line, col = parse(target, cwd)
    if not os.path.exists(path):
        root = git_root(cwd) if os.path.isdir(cwd) else None
        if root and not os.path.isabs(target.strip().lstrip("`'\"(<")):
            alt, *_ = parse(target, root)
            if os.path.exists(alt):
                path = alt
    return (path, line, col) if os.path.exists(path) else None


def git_root(path):
    d = path if os.path.isdir(path) else os.path.dirname(path)
    r = subprocess.run(["git", "-C", d, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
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
        if dry == "1":
            print(" ".join(cmd))
        else:  # a file path: the hint overlay has no visible stdout
            with open(dry, "a") as f:
                f.write(" ".join(cmd) + "\n")
        return
    try:
        subprocess.run(cmd, check=True, capture_output=True)
    except FileNotFoundError:
        raise OSError(f"{cmd[0]!r} is not on PATH") from None


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    found = resolve(sys.argv[1], os.getcwd())
    if not found:
        sys.exit(f"open-in: no such file: {sys.argv[1]}")
    try:
        open_in_editor(*found, template=editor_from_settings(read_settings()))
    except (ValueError, OSError) as err:
        sys.exit(str(err))


if __name__ == "__main__":
    main()
