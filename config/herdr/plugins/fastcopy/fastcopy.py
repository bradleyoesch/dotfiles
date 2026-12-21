#!/usr/bin/env python3
# fastcopy: a herdr plugin ported from tmux-fastcopy
# Copyright (C) 2023 Abhinav Gupta (tmux-fastcopy)
# Copyright (C) 2026 Bradley Oesch (this port)
#
# Translated from tmux-fastcopy's Go source to Python and adapted to herdr by
# Bradley Oesch in December 2026: https://github.com/abhinav/tmux-fastcopy
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License along
# with this program; if not, write to the Free Software Foundation, Inc.,
# 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA.
# See LICENSE in this folder for the full text.
"""Fastcopy for herdr: label the text in a pane and copy what you pick.

A port of tmux-fastcopy (github.com/abhinav/tmux-fastcopy) to a herdr plugin.
Its matching, label generation, keys, colors, actions, and environment follow
tmux-fastcopy; see README.md for the differences.

Two entrypoints, both run by herdr-plugin.toml:

  fastcopy.py open   The plugin action. It reads the focused pane, the other
                     panes in its tab, and the layout, renders the first frame,
                     and opens the "ui" overlay over that pane.
  fastcopy.py ui     The overlay. It redraws the screen as it was, labels the
                     matches in the target pane, and runs the action on the pick.
"""

import json
import os
import re
import select
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import termios
import time
import traceback
import tty
import unicodedata

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11: the tomli backport has the same API
    try:
        import tomli as tomllib
    except ModuleNotFoundError:
        tomllib = None

# Same defaults as tmux-fastcopy's @fastcopy-regex-* options.
DEFAULT_REGEXES = {
    "ipv4": r"\b\d{1,3}(?:\.\d{1,3}){3}\b",
    "gitsha": r"\b[0-9a-f]{7,40}\b",
    "hexaddr": r"\b(?i)0x[0-9a-f]{2,}\b",
    "hexcolor": r"(?i)#(?:[0-9a-f]{3}|[0-9a-f]{6})\b",
    "int": r"(?:-?|\b)\d{4,}\b",
    "path": r"(?:[\w\-\.]+|~)?(?:/[\w\-\.]+){2,}\b",
    "uuid": r"\b(?i)[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b",
    "isodate": r"\d{4}-\d{2}-\d{2}",
}
DEFAULT_ALPHABET = "abcdefghijklmnopqrstuvwxyz"

# tmux-fastcopy's colors, as SGR parameters.
STYLE_NORMAL = "0"
STYLE_MATCH = "32"  # green
STYLE_SKIPPED = "90"  # gray: a match whose label doesn't start with the input
STYLE_LABEL = "31"  # red
STYLE_LABEL_TYPED = "33"  # yellow
STYLE_SELECTED = "33"  # yellow: picked in multi-select mode
STYLE_DESELECT = "38;5;88"  # dark red: label that unpicks it
STYLE_BACKDROP = "38;5;240"  # the other panes and the pane borders
STYLE_ERROR = "1;31"

HERDR_TIMEOUT = 5  # seconds to wait for one herdr socket request
ACTION_TIMEOUT = 10  # seconds an action may run before it's killed
STALE_SNAPSHOT_AGE = 3600  # seconds before an unopened snapshot is deleted
SNAPSHOT_PREFIX = "fastcopy-snapshot-"


class ConfigError(ValueError):
    pass


# --- Configuration -----------------------------------------------------------


def default_action():
    for cmd in (["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "-ib"]):
        if shutil.which(cmd[0]):
            return shlex.join(cmd)
    return ""


def load_config(path):
    """Read config.toml and fill in tmux-fastcopy's defaults.

    An empty regex removes that default, like setting a tmux-fastcopy regex
    option to "". Raises ConfigError, naming the file and key, for a setting
    it can't use.
    """
    data = {}
    if path and os.path.exists(path):
        if tomllib is None:
            raise ConfigError(f"reading {path} needs Python 3.11 or newer, or the tomli package")
        try:
            with open(path, "rb") as f:
                data = tomllib.load(f)
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as err:
            raise ConfigError(f"{path}: {err}") from err

    def setting(key, default):
        value = data.get(key, default)
        if not isinstance(value, str):
            raise ConfigError(f"{path}: {key} must be a string, not {value!r}")
        return value

    regex_table = data.get("regex", {})
    if not isinstance(regex_table, dict):
        raise ConfigError(f"{path}: regex must be a table, like [regex]")
    regexes = dict(DEFAULT_REGEXES)
    for name, body in regex_table.items():
        if not isinstance(body, str):
            raise ConfigError(f"{path}: regex {name} must be a string, not {body!r}")
        regexes[name] = body
    # Typed keys are lowercased, since uppercase means shift, so labels must be too.
    alphabet = setting("alphabet", "").lower() or DEFAULT_ALPHABET
    if (
        len(alphabet) < 2
        or len(set(alphabet)) != len(alphabet)
        or not all(ch.isprintable() and not ch.isspace() for ch in alphabet)
    ):
        raise ConfigError(f"{path}: alphabet needs at least two unique, typeable letters: {alphabet!r}")
    order = setting("order", "alphabetical")
    if order not in ORDERS:
        raise ConfigError(f"{path}: order must be one of {', '.join(ORDERS)}: {order!r}")
    config = {
        "action": setting("action", default_action()),
        "shift_action": setting("shift_action", ""),
        "alphabet": alphabet,
        "order": order,
        "regexes": {name: body for name, body in regexes.items() if body},
    }
    for key in ("action", "shift_action"):
        try:
            shlex.split(config[key])
        except ValueError as err:
            raise ConfigError(f"{path}: {key} {config[key]!r}: {err}") from err
    return config


def config_path():
    if os.environ.get("FASTCOPY_CONFIG"):
        return os.environ["FASTCOPY_CONFIG"]
    config_dir = os.environ.get("HERDR_PLUGIN_CONFIG_DIR")
    return os.path.join(config_dir, "config.toml") if config_dir else None


# --- Matching ----------------------------------------------------------------

_INLINE_FLAGS = re.compile(r"\(\?([imsU]+)\)")


def go_regex_to_python(pattern):
    """Translate the Go regexp syntax tmux-fastcopy users write into Python's.

    Go allows a flag group like (?i) anywhere and applies it until the end of
    the enclosing group. Python only allows one at the very start, so each
    later one becomes a scoped group, (?i:...), that runs to the same place.
    """
    start = 0
    while True:
        m = _find_unescaped(_INLINE_FLAGS, pattern, start)
        if m is None:
            return pattern
        if m.start() == 0:
            # Python allows a leading flag group, but not Go's ungreedy U.
            flags = m.group(1).replace("U", "")
            group = f"(?{flags})" if flags else ""
            pattern = group + pattern[m.end() :]
            start = len(group)
            continue
        end = _enclosing_group_end(pattern, m.end())
        flags = m.group(1).replace("U", "")  # Go's ungreedy flag has no Python form
        pattern = (
            pattern[: m.start()] + f"(?{flags}:" + pattern[m.end() : end] + ")" + pattern[end:]
        )
        start = m.start() + len(flags) + 3


def _find_unescaped(regex, pattern, start):
    for m in regex.finditer(pattern, start):
        if not _is_escaped_or_in_class(pattern, m.start()):
            return m
    return None


def _is_escaped_or_in_class(pattern, pos):
    in_class = False
    i = 0
    while i < pos:
        c = pattern[i]
        if c == "\\":
            i += 2
            continue
        if c == "[":
            in_class = True
        elif c == "]":
            in_class = False
        i += 1
    return in_class or i > pos


def _enclosing_group_end(pattern, pos):
    depth = 0
    in_class = False
    i = pos
    while i < len(pattern):
        c = pattern[i]
        if c == "\\":
            i += 2
            continue
        if in_class:
            in_class = c != "]"
        elif c == "[":
            in_class = True
        elif c == "(":
            depth += 1
        elif c == ")":
            if depth == 0:
                return i
            depth -= 1
        i += 1
    return len(pattern)


def compile_regexes(regexes):
    compiled = []
    for name, body in regexes.items():
        try:
            compiled.append((name, re.compile(go_regex_to_python(body), re.ASCII)))
        except re.error as err:
            raise ConfigError(f"regex {name!r} doesn't compile: {err}") from err
    return compiled


def find_matches(text, compiled):
    """Return (regex name, start, end) for each match to label.

    Like tmux-fastcopy, a regex with a capturing group selects its first group,
    and of overlapping matches the one that starts first, then the longest,
    wins.
    """
    found = []
    for name, regex in compiled:
        group = 1 if regex.groups > 0 else 0
        for m in regex.finditer(text):
            if m.start(group) == m.end(group):  # unmatched group, or empty text
                continue
            found.append((m.start(), m.end(), name, m.start(group), m.end(group)))
    found.sort(key=lambda f: (f[0], -(f[1] - f[0])))
    kept = []
    for f in found:
        if kept and f[0] < kept[-1][1]:
            continue
        kept.append(f)
    return [(name, sel_start, sel_end) for _, _, name, sel_start, sel_end in kept]


# --- Labels ------------------------------------------------------------------


class _GoHeap:
    """Go's container/heap, so ties break exactly as in tmux-fastcopy.

    Python's heapq orders equal frequencies differently, which would give
    different labels than tmux-fastcopy for the same screen.
    """

    def __init__(self, items, key):
        self.items = list(items)
        self.key = key
        n = len(self.items)
        for i in range(n // 2 - 1, -1, -1):
            self._down(i, n)

    def __len__(self):
        return len(self.items)

    def _less(self, i, j):
        return self.key(self.items[i]) < self.key(self.items[j])

    def _swap(self, i, j):
        self.items[i], self.items[j] = self.items[j], self.items[i]

    def _up(self, j):
        while j > 0:
            i = (j - 1) // 2
            if not self._less(j, i):
                break
            self._swap(i, j)
            j = i

    def _down(self, i, n):
        while True:
            j1 = 2 * i + 1
            if j1 >= n:
                break
            j = j1
            if j1 + 1 < n and self._less(j1 + 1, j1):
                j = j1 + 1
            if not self._less(j, i):
                break
            self._swap(i, j)
            i = j

    def push(self, item):
        self.items.append(item)
        self._up(len(self.items) - 1)

    def pop(self):
        n = len(self.items) - 1
        self._swap(0, n)
        self._down(0, n)
        return self.items.pop()


def huffman_labels(base, freqs):
    """Prefix-free labels, as digit lists in the given base, shortest for the most frequent.

    A port of go.abhg.dev/algorithm/huffman, which tmux-fastcopy uses.
    Copyright (c) 2024, Abhinav Gupta. BSD 3-Clause License; see
    LICENSE.huffman-go in this folder for its notice, conditions, and disclaimer.
    """
    if len(freqs) == 0:
        return []
    if len(freqs) == 1:
        return [[0]]
    # node: [freq, parent, sibling index]
    nodes = [[f, -1, -1] for f in freqs]
    heap = _GoHeap(range(len(freqs)), key=lambda idx: nodes[idx][0])

    def combine(num_children):
        parent = len(nodes)
        nodes.append([0, -1, -1])
        freq = 0
        for i in range(num_children):
            if not len(heap):
                break
            child = heap.pop()
            nodes[child][1] = parent
            nodes[child][2] = i
            freq += nodes[child][0]
        nodes[parent][0] = freq
        heap.push(parent)

    combine(2 + (len(heap) - 2) % (base - 1))
    while len(heap) > 1:
        combine(base)

    labels = []
    for idx in range(len(freqs)):
        label = []
        node = idx
        while nodes[node][1] != -1:
            label.append(nodes[node][2])
            node = nodes[node][1]
        labels.append(label[::-1])
    return labels


class Hint:
    def __init__(self, label, text, matches):
        self.label = label
        self.text = text
        self.matches = matches  # [(regex name, start, end)]
        self.selected = False


ORDERS = ("top-down", "bottom-up", "alphabetical")


def generate_hints(alphabet, text, matches, order="alphabetical"):
    """One hint per unique matched text, so repeats share a label.

    "alphabetical" is tmux-fastcopy's order: sort the texts, then give the
    shortest labels to the most frequent ones. "top-down" hands out labels in
    reading order (a, b, c, ...) by each text's first appearance, and
    "bottom-up" does the same from the bottom right by each text's last one.
    When the alphabet runs out, the earliest texts keep the one-letter labels.
    """
    by_text = {}
    for m in matches:
        by_text.setdefault(text[m[1] : m[2]], []).append(m)
    if order == "alphabetical":
        unique = sorted(by_text)
        labels = huffman_labels(len(alphabet), [len(by_text[t]) for t in unique])
    else:
        unique = list(by_text)  # dicts keep insertion order: first appearance
        if order == "bottom-up":
            unique.sort(key=lambda t: by_text[t][-1][1], reverse=True)
        # Equal weights give a prefix-free set; hand it out shortest first.
        labels = sorted(huffman_labels(len(alphabet), [1] * len(unique)), key=lambda l: (len(l), l))
    return [
        Hint("".join(alphabet[i] for i in label), t, by_text[t])
        for label, t in zip(labels, unique)
    ]


# --- Selection state ---------------------------------------------------------


class Selector:
    """tmux-fastcopy's key handling, without the terminal.

    feed() returns None to keep going or a (text, regex names, shift) tuple
    when the user has picked something.
    """

    def __init__(self, hints):
        self.hints = hints
        self.by_label = {h.label: h for h in hints}
        self.input = ""
        self.shift = False
        self.multi = False

    def backspace(self):
        self.input = self.input[:-1]

    def tab(self):
        if not self.multi:
            self.multi = True
            return None
        self.multi = False
        return self._selection()

    def enter(self):
        return self._selection() if self.multi else None

    def feed(self, ch):
        self.shift = ch != ch.lower()
        self.input += ch.lower()
        hint = self.by_label.get(self.input)
        if hint is None:
            return None
        hint.selected = not hint.selected
        self.input = ""
        return None if self.multi else self._selection()

    def _selection(self):
        picked = [h for h in self.hints if h.selected]
        if not picked:
            return None
        for h in picked:
            h.selected = False
        names = sorted({m[0] for h in picked for m in h.matches})
        return " ".join(h.text for h in picked), names, self.shift

    def annotations(self):
        """Map text index -> (style, overlay char or None) for the current input."""
        anns = {}
        for h in self.hints:
            typed = "" if h.selected else self.input
            match_style, label_style = STYLE_MATCH, STYLE_LABEL
            if h.selected:
                match_style, label_style = STYLE_SELECTED, STYLE_DESELECT
            shown = h.label.startswith(typed)
            for _, start, end in h.matches:
                if shown:
                    for i, ch in enumerate(h.label):
                        style = STYLE_LABEL_TYPED if i < len(typed) else label_style
                        anns[start + i] = (style, ch)
                    start += len(h.label)
                for i in range(start, end):
                    anns.setdefault(i, (match_style if shown else STYLE_SKIPPED, None))
        return anns


# --- herdr -------------------------------------------------------------------


class HerdrError(Exception):
    pass


def herdr(method, **params):
    """Send one request over herdr's socket API and return its result.

    The socket answers in well under a millisecond; each `herdr` CLI call
    costs about 25 ms to start the binary. Every failure, including a herdr
    that doesn't answer within HERDR_TIMEOUT, raises HerdrError.
    """
    path = os.environ.get("HERDR_SOCKET_PATH")
    if not path:
        raise HerdrError(f"{method}: HERDR_SOCKET_PATH isn't set; run fastcopy from herdr")
    try:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(HERDR_TIMEOUT)
            sock.connect(path)
            request = {"id": "fastcopy", "method": method, "params": params}
            sock.sendall((json.dumps(request) + "\n").encode())
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf += chunk
    except socket.timeout as err:
        raise HerdrError(f"{method}: herdr didn't answer within {HERDR_TIMEOUT}s") from err
    except OSError as err:
        raise HerdrError(f"{method}: can't reach herdr at {path}: {err}") from err
    try:
        response = json.loads(buf)
    except ValueError as err:
        raise HerdrError(f"{method}: unreadable reply from herdr: {buf[:200]!r}") from err
    if not isinstance(response, dict) or "result" not in response and "error" not in response:
        raise HerdrError(f"{method}: unexpected reply from herdr: {buf[:200]!r}")
    if "error" in response:
        error = response["error"]
        message = error.get("message") if isinstance(error, dict) else error
        raise HerdrError(f"{method}: {message}")
    return response["result"]


def notify(title, body=""):
    """Show a herdr notification, if herdr can be reached; never raises.

    Errors in the overlay would otherwise vanish when its pane closes.
    """
    try:
        herdr("notification.show", title=title[:80], body=body[:240])
    except Exception:  # noqa: BLE001 - reporting an error must not raise another
        pass


def read_pane(pane_id):
    return herdr("pane.read", pane_id=pane_id, source="visible", format="text")["read"]["text"].split("\n")


def herdr_ui_config():
    """The [ui] settings that decide where herdr draws pane borders."""
    path = os.environ.get("HERDR_CONFIG_PATH") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "herdr", "config.toml"
    )
    ui = {}
    if os.path.exists(path):
        try:
            if tomllib is None:
                raise ValueError("needs Python 3.11 or newer, or the tomli package")
            with open(path, "rb") as f:
                ui = tomllib.load(f).get("ui", {})
            if not isinstance(ui, dict):
                raise ValueError("[ui] isn't a table")
        except (OSError, ValueError) as err:  # TOMLDecodeError is a ValueError
            print(f"fastcopy: can't read {path}, assuming herdr's default borders: {err}", file=sys.stderr)
            ui = {}
    borders = ui.get("pane_borders", "auto")
    if borders is True:
        borders = "auto"
    elif borders is False:
        borders = "off"
    return {
        "borders": borders,
        "outer_borders": ui.get("pane_outer_borders", True),
        "gaps": ui.get("pane_gaps", True),
        "scrollbars": ui.get("pane_scrollbars", True),
    }


def take_snapshot(target):
    """Everything the overlay draws, read before it opens.

    Opening the overlay splits the target pane, which changes the rects herdr
    reports until the overlay closes, so this has to run first.
    """
    layout = herdr("pane.layout", pane_id=target)["layout"]
    ui = herdr_ui_config()
    _, others, _ = plan_screen(layout, target, ui)

    def read_or_blank(pane_id):
        try:
            return read_pane(pane_id)
        except HerdrError:
            return []

    texts = {pane_id: read_or_blank(pane_id) for pane_id in [target] + [p for p, _, _ in others]}
    cwd = herdr("pane.get", pane_id=target)["pane"].get("foreground_cwd")
    return {
        "target": target,
        "cwd": cwd,
        "layout": layout,
        "ui": ui,
        "lines": texts.pop(target),
        "others": texts,
    }


# --- Geometry ----------------------------------------------------------------
# Mirrors herdr's src/ui/panes.rs (apply_pane_chrome, zoomed_pane_borders) so
# the overlay can draw each pane's text where herdr drew it.

TOP, RIGHT, BOTTOM, LEFT = "top", "right", "bottom", "left"
ALL = frozenset((TOP, RIGHT, BOTTOM, LEFT))


def _shows_borders(ui, multi_pane):
    return ui["borders"] != "off" and (multi_pane or ui["borders"] == "always")


def zoomed_borders(ui, multi_pane):
    return ALL if _shows_borders(ui, multi_pane) and ui["outer_borders"] else frozenset()


def tab_borders(ui, panes):
    """Borders herdr draws around each pane of an unzoomed tab, by pane id."""
    multi = len(panes) > 1
    rects = [p["rect"] for p in panes]
    outer = (
        min(r["x"] for r in rects),
        min(r["y"] for r in rects),
        max(r["x"] + r["width"] for r in rects),
        max(r["y"] + r["height"] for r in rects),
    )
    result = {}
    for p in panes:
        r = p["rect"]
        if not _shows_borders(ui, multi):
            result[p["pane_id"]] = frozenset()
            continue
        b = set(ALL)
        if not ui["gaps"]:
            right = any(o["x"] == r["x"] + r["width"] and _overlaps(r, o, "y") for o in rects)
            below = any(o["y"] == r["y"] + r["height"] and _overlaps(r, o, "x") for o in rects)
            if right:
                b.discard(RIGHT)
            if below:
                b.discard(BOTTOM)
        if not ui["outer_borders"]:
            if r["x"] == outer[0]:
                b.discard(LEFT)
            if r["y"] == outer[1]:
                b.discard(TOP)
            if r["x"] + r["width"] == outer[2]:
                b.discard(RIGHT)
            if r["y"] + r["height"] == outer[3]:
                b.discard(BOTTOM)
        result[p["pane_id"]] = frozenset(b)
    return result


def _overlaps(a, b, axis):
    size = "height" if axis == "y" else "width"
    return a[axis] < b[axis] + b[size] and b[axis] < a[axis] + a[size]


def overlay_size(layout, ui):
    """The overlay's terminal size in (cols, rows): the tab area inside its borders."""
    area, b = layout["area"], zoomed_borders(ui, True)
    cols = area["width"] - (LEFT in b) - (RIGHT in b)
    rows = area["height"] - (TOP in b) - (BOTTOM in b)
    if ui.get("scrollbars", True) and cols > 4:
        cols -= 1  # herdr's scrollbar gutter
    return cols, rows


def plan_screen(layout, target_id, ui):
    """Where to draw each pane, relative to the overlay's own text area.

    Returns (target origin, [(pane id, origin, size)] for the other panes,
    [(rect, borders)] to outline). The overlay is a zoomed pane over the whole
    tab area, so a pane's text sits at its inner origin minus the overlay's.
    """
    area = layout["area"]
    overlay_b = zoomed_borders(ui, True)
    ox = area["x"] + (LEFT in overlay_b)
    oy = area["y"] + (TOP in overlay_b)

    def origin(rect, borders):
        return (rect["x"] + (LEFT in borders) - ox, rect["y"] + (TOP in borders) - oy)

    panes = layout["panes"]
    if layout.get("zoomed") or len(panes) == 1 and not _shows_borders(ui, False):
        b = zoomed_borders(ui, len(panes) > 1) if layout.get("zoomed") else frozenset()
        return origin(area, b), [], []

    borders = tab_borders(ui, panes)
    others, outlines = [], []
    target = (0, 0)
    for p in panes:
        r, b = p["rect"], borders[p["pane_id"]]
        o = origin(r, b)
        size = (r["width"] - (LEFT in b) - (RIGHT in b), r["height"] - (TOP in b) - (BOTTOM in b))
        if p["pane_id"] == target_id:
            target = o
        else:
            others.append((p["pane_id"], o, size))
        if b:
            rel = dict(r, x=r["x"] - ox, y=r["y"] - oy)
            outlines.append((rel, b))
    return target, others, outlines


# --- Drawing -----------------------------------------------------------------


def char_width(ch):
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


class Screen:
    """A grid of (char, style) cells; None marks the right half of a wide char."""

    def __init__(self, cols, rows):
        self.cols, self.rows = cols, rows
        self.cells = [[(" ", STYLE_NORMAL)] * cols for _ in range(rows)]

    def put(self, x, y, ch, style):
        if unicodedata.category(ch) == "Cc":
            ch = " "  # a tab or escape would move the cursor or restyle the terminal
        w = max(char_width(ch), 1)
        if not (0 <= y < self.rows and 0 <= x and x + w <= self.cols):
            return
        row = self.cells[y]
        # Blank the other half of any wide char this covers part of, or the
        # row would lose or gain a column.
        if row[x] is None:
            row[x - 1] = (" ", row[x - 1][1])
        end = x + w
        if end < self.cols and row[end] is None:
            row[end] = (" ", row[end - 1][1] if row[end - 1] else style)
        row[x] = (ch, style)
        if w == 2:
            row[x + 1] = None

    def text(self, x, y, lines, style, size=None):
        for r, line in enumerate(lines):
            if size and r >= size[1]:
                break
            col = 0
            for ch in line:
                w = char_width(ch)
                if size and col + w > size[0]:
                    break
                if w:
                    self.put(x + col, y + r, ch, style)
                col += w

    def outline(self, rect, borders):
        """Draw a box like herdr's, merging into junctions where boxes meet."""
        x0, y0 = rect["x"], rect["y"]
        x1, y1 = x0 + rect["width"] - 1, y0 + rect["height"] - 1
        seg = getattr(self, "_seg", None)
        if seg is None:
            seg = self._seg = {}

        def mark(x, y, *dirs):
            seg.setdefault((x, y), set()).update(dirs)

        if TOP in borders:
            for x in range(x0, x1 + 1):
                mark(x, y0, *(d for d, ok in (("l", x > x0), ("r", x < x1)) if ok))
        if BOTTOM in borders:
            for x in range(x0, x1 + 1):
                mark(x, y1, *(d for d, ok in (("l", x > x0), ("r", x < x1)) if ok))
        if LEFT in borders:
            for y in range(y0, y1 + 1):
                mark(x0, y, *(d for d, ok in (("u", y > y0), ("d", y < y1)) if ok))
        if RIGHT in borders:
            for y in range(y0, y1 + 1):
                mark(x1, y, *(d for d, ok in (("u", y > y0), ("d", y < y1)) if ok))
        for (x, y), dirs in seg.items():
            ch = _BOX.get(frozenset(dirs))
            if ch:
                self.put(x, y, ch, STYLE_BACKDROP)

    def render(self, cols=None, rows=None):
        """The escape sequences that draw the grid, clipped to cols x rows if given.

        Clipping keeps a terminal that shrank from wrapping or scrolling.
        """
        cols = self.cols if cols is None else cols
        out = ["\x1b[?25l"]
        for y, row in enumerate(self.cells[:rows]):
            out.append(f"\x1b[{y + 1};1H\x1b[0m")
            style = STYLE_NORMAL
            for x, cell in enumerate(row):
                if cell is None:
                    continue
                ch, s = cell
                if x + max(char_width(ch), 1) > cols:
                    break
                if s != style:
                    out.append(f"\x1b[0;{s}m")
                    style = s
                out.append(ch)
            # No erase-to-end-of-line: the row already covers every column, and
            # after a write to the last column it would erase that character.
            out.append("\x1b[0m")
        return "".join(out)


class Painter:
    """Writes render() with write(), deferring a call that arrives mid-write.

    The SIGWINCH handler runs between any two bytecodes, so it can interrupt a
    write in progress; writing again from there would raise RuntimeError on a
    buffered stream. The deferred call runs once the write in progress ends.
    """

    def __init__(self, render, write):
        self.render, self.write = render, write
        self.busy = self.pending = False

    def __call__(self, *_):
        if self.busy:
            self.pending = True
            return
        self.busy = True
        try:
            self.pending = True
            while self.pending:
                self.pending = False
                self.write(self.render())
        finally:
            self.busy = False


def status_line(message, cols):
    """message on one line that fits in cols without wrapping."""
    line = " ".join(message.split())
    width = max(cols - 1, 0)
    return line if len(line) <= width else line[: max(width - 1, 0)] + "…"


_BOX = {
    frozenset("udlr"): "┼",
    frozenset("udl"): "┤",
    frozenset("udr"): "├",
    frozenset("ulr"): "┴",
    frozenset("dlr"): "┬",
    frozenset("ud"): "│",
    frozenset("u"): "│",
    frozenset("d"): "│",
    frozenset("lr"): "─",
    frozenset("l"): "─",
    frozenset("r"): "─",
    frozenset("dr"): "┌",
    frozenset("dl"): "┐",
    frozenset("ur"): "└",
    frozenset("ul"): "┘",
}


def fit_lines(lines, rows):
    """Trim a pane's lines to the rows the overlay can show.

    A lone pane has no border but the overlay does, so it can be a row short.
    Drop trailing blank rows first, then the oldest rows.
    """
    lines = list(lines)
    while len(lines) > rows and lines and not lines[-1].strip():
        lines.pop()
    return lines[len(lines) - rows :] if len(lines) > rows else lines


def draw(screen, backdrop, origin, lines, selector):
    """Draw the backdrop, then the target pane's text with its labels."""
    screen.cells = [row[:] for row in backdrop]
    anns = selector.annotations()
    x0, y0 = origin
    idx = 0
    for r, line in enumerate(lines):
        col = 0
        for ch in line:
            style, overlay = anns.get(idx, (STYLE_NORMAL, None))
            shown = overlay or ch
            w = char_width(ch)
            if w:
                screen.put(x0 + col, y0 + r, shown, style)
                if overlay and w == 2:
                    screen.put(x0 + col + 1, y0 + r, " ", style)
            col += w
            idx += 1
        idx += 1  # the newline joining this line to the next


# --- Actions -----------------------------------------------------------------


class ActionError(Exception):
    pass


def run_action(action, selection, cwd, target_id):
    """Run a tmux-fastcopy-style action: {} is the selection, else it goes to stdin.

    Raises ActionError if the action can't start, fails, or runs longer than
    ACTION_TIMEOUT.
    """
    text, names, _ = selection
    try:
        args = shlex.split(action)
    except ValueError as err:
        raise ActionError(f"{action!r}: {err}") from err
    if not args:
        return
    args[0] = os.path.expanduser(args[0])
    # Without {}, the selection goes to stdin. With it, stdin is empty: the
    # overlay's terminal is in raw mode, and its keys aren't the action's.
    io = {"input": text}
    if "{}" in args:
        i = args.index("{}")
        args[i] = text
        io = {"stdin": subprocess.DEVNULL}
    env = dict(os.environ, FASTCOPY_REGEX_NAME=" ".join(names), FASTCOPY_TARGET_PANE_ID=target_id)
    # Output goes to a file, not a pipe: xclip and xsel leave a child serving
    # the clipboard that holds the pipe open, so reading it to the end hangs.
    with tempfile.TemporaryFile() as output:
        try:
            proc = subprocess.run(
                args,
                text=True,
                stdout=output,
                stderr=output,
                cwd=cwd if cwd and os.path.isdir(cwd) else None,
                env=env,
                timeout=ACTION_TIMEOUT,
                **io,
            )
        except subprocess.TimeoutExpired as err:
            raise ActionError(f"{args[0]} timed out after {ACTION_TIMEOUT}s") from err
        except OSError as err:
            raise ActionError(f"can't run {args[0]}: {err.strerror or err}") from err
        if proc.returncode != 0:
            output.seek(0)
            detail = output.read(4096).decode("utf-8", "replace").strip()
            raise ActionError(f"{args[0]} exited with {proc.returncode}" + (f": {detail}" if detail else ""))


# --- Entrypoints -------------------------------------------------------------


class View:
    """The overlay's screen for one snapshot: backdrop, target text, and labels."""

    def __init__(self, snapshot, config, cols, rows):
        origin, others, outlines = plan_screen(snapshot["layout"], snapshot["target"], snapshot["ui"])
        self.lines = fit_lines(snapshot["lines"], rows - max(origin[1], 0))
        self.origin = (max(origin[0], 0), max(origin[1], 0))
        text = "\n".join(self.lines)
        matches = find_matches(text, compile_regexes(config["regexes"]))
        hints = generate_hints(config["alphabet"], text, matches, config["order"])
        self.selector = Selector(hints)

        self.screen = Screen(cols, rows)
        for pane_id, o, size in others:
            self.screen.text(o[0], o[1], snapshot["others"].get(pane_id, []), STYLE_BACKDROP, size)
        for rect, borders in outlines:
            self.screen.outline(rect, borders)
        self.backdrop = [row[:] for row in self.screen.cells]

    def frame(self, cols=None, rows=None):
        draw(self.screen, self.backdrop, self.origin, self.lines, self.selector)
        return self.screen.render(cols, rows)


def save_snapshot(target):
    """Snapshot target's tab and render the overlay's first frame.

    Returns the snapshot's path, with the frame next to it with .frame added,
    or None when the pane has nothing to label.
    """
    snapshot = take_snapshot(target)
    config = load_config(config_path())
    cols, rows = overlay_size(snapshot["layout"], snapshot["ui"])
    view = View(snapshot, config, cols, rows)
    if not view.selector.hints:
        return None
    frame = view.frame()
    state_dir = os.environ.get("HERDR_PLUGIN_STATE_DIR")
    if state_dir:
        os.makedirs(state_dir, exist_ok=True)
        remove_stale_snapshots(state_dir)
    # mkstemp makes a file only this user can read, with a name no one can
    # guess, so the pane's text stays private even in a shared temp folder.
    fd, path = tempfile.mkstemp(prefix=SNAPSHOT_PREFIX, suffix=".json", dir=state_dir or None)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(snapshot, f)
        frame_fd = os.open(path + ".frame", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(frame_fd, "w", encoding="utf-8") as f:
            f.write(frame)
    except BaseException:
        remove_snapshot(path)
        raise
    return path


def remove_stale_snapshots(state_dir):
    """Delete snapshots whose overlay never started, such as after a crash."""
    cutoff = time.time() - STALE_SNAPSHOT_AGE
    try:
        names = os.listdir(state_dir)
    except OSError:
        return
    for name in names:
        if not name.startswith(SNAPSHOT_PREFIX):
            continue
        path = os.path.join(state_dir, name)
        try:
            if os.path.getmtime(path) < cutoff:
                os.remove(path)
        except OSError:
            pass


def load_snapshot(path):
    """Read the snapshot that cmd_open saved, and delete its files even if that fails."""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    finally:
        remove_snapshot(path)


def cmd_open():
    """Save a snapshot and first frame, then open the overlay.

    The overlay's command prints the saved frame with cat before Python starts,
    so the overlay never shows up blank.
    """
    target = os.environ.get("HERDR_PANE_ID")
    if not target:
        raise HerdrError("no focused pane to copy from")
    path = save_snapshot(target)
    if path is None:
        notify("fastcopy", "Nothing to copy in this pane")
        return
    try:
        herdr(
            "plugin.pane.open",
            plugin_id=os.environ.get("HERDR_PLUGIN_ID", "bradleyoesch.fastcopy"),
            entrypoint="ui",
            env={"FASTCOPY_SNAPSHOT": path},
        )
    except (OSError, HerdrError):
        remove_snapshot(path)
        raise


def remove_snapshot(path):
    for p in (path, path + ".frame"):
        try:
            os.remove(p)
        except OSError:
            pass


class Terminal:
    def __enter__(self):
        self.fd = sys.stdin.fileno()
        self.saved = termios.tcgetattr(self.fd)
        tty.setraw(self.fd)
        return self

    def __exit__(self, *exc):
        sys.stdout.write("\x1b[0m\x1b[?25h")
        sys.stdout.flush()
        termios.tcsetattr(self.fd, termios.TCSADRAIN, self.saved)

    def keys(self):
        """Yield keys: one character, or a name like "esc", "tab", "enter"."""
        buf = b""
        while True:
            data = os.read(self.fd, 64)
            if not data:  # the terminal closed
                return
            buf += data
            while buf:
                b = buf[0]
                if b == 0x1B:
                    if len(buf) == 1 and not select.select([self.fd], [], [], 0.03)[0]:
                        buf = b""
                        yield "esc"
                        continue
                    if len(buf) == 1:
                        buf += os.read(self.fd, 64)
                    buf = _skip_escape_sequence(buf)
                    continue
                if b == 0x03:
                    buf = buf[1:]
                    yield "ctrl-c"
                elif b == 0x09:
                    buf = buf[1:]
                    yield "tab"
                elif b in (0x0D, 0x0A):
                    buf = buf[1:]
                    yield "enter"
                elif b in (0x7F, 0x08):
                    buf = buf[1:]
                    yield "backspace"
                elif b < 0x20:
                    buf = buf[1:]
                else:
                    n = 1 if b < 0x80 else 2 if b < 0xE0 else 3 if b < 0xF0 else 4
                    if len(buf) < n:
                        break
                    ch, buf = buf[:n].decode("utf-8", "replace"), buf[n:]
                    yield ch


def _skip_escape_sequence(buf):
    """Drop an escape sequence (arrows, kitty keys, ...) from the front of buf."""
    if len(buf) >= 2 and buf[1:2] in (b"[", b"O"):
        i = 2
        while i < len(buf) and not (0x40 <= buf[i] <= 0x7E):
            i += 1
        return buf[i + 1 :]
    return buf[2:]


def terminal_size(fallback):
    try:
        size = os.get_terminal_size(sys.stdout.fileno())
    except (OSError, ValueError):
        return fallback
    return (size.columns, size.lines) if size.columns and size.lines else fallback


def write_out(text):
    # UTF-8 whatever the locale, since the frame has box-drawing characters.
    sys.stdout.buffer.write(text.encode("utf-8", "replace"))
    sys.stdout.buffer.flush()


def cmd_ui():
    path = os.environ.get("FASTCOPY_SNAPSHOT")
    if not path:
        raise HerdrError("FASTCOPY_SNAPSHOT isn't set; the bradleyoesch.fastcopy.open action opens this overlay")
    snapshot = load_snapshot(path)
    target = snapshot["target"]
    config = load_config(config_path())
    size = terminal_size(overlay_size(snapshot["layout"], snapshot["ui"]))
    view = View(snapshot, config, *size)
    selector = view.selector
    clear = False

    def render():
        nonlocal clear
        prefix = "\x1b[2J" if clear else ""
        clear = False
        return prefix + view.frame(*size)

    redraw = Painter(render, write_out)

    def on_resize(*_):
        # The snapshot doesn't change, so redraw it clipped to the new size.
        nonlocal size, clear
        size, clear = terminal_size(size), True
        redraw()

    selection = None
    with Terminal() as term:
        signal.signal(signal.SIGWINCH, on_resize)
        redraw()
        for key in term.keys():
            if key in ("esc", "ctrl-c"):
                break
            if key == "backspace":
                selector.backspace()
            elif key == "tab":
                selection = selector.tab()
            elif key == "enter":
                selection = selector.enter()
            elif len(key) == 1:
                selection = selector.feed(key)
            if selection:
                break
            redraw()

        if selection:
            shift = selection[2]
            action = config["shift_action"] if shift else config["action"]
            error = None
            if action:
                try:
                    run_action(action, selection, snapshot["cwd"], target)
                except ActionError as err:
                    error = str(err)
            elif not shift:  # an unset shift_action does nothing, like tmux-fastcopy
                error = "no clipboard command found (pbcopy, wl-copy, xclip, xsel); set action in config.toml"
            if error:
                signal.signal(signal.SIGWINCH, signal.SIG_IGN)  # keep the message on screen
                cols, rows = size
                message = status_line(f"fastcopy: {error}", cols - 10) + " (any key)"
                write_out(f"\x1b[{rows};1H\x1b[0;{STYLE_ERROR}m{message}\x1b[0m\x1b[K")
                os.read(term.fd, 64)


def fail(message):
    """Report an error where the user sees it, then exit.

    stderr ends up in `herdr plugin log list --plugin bradleyoesch.fastcopy` for the action;
    the overlay's pane closes when it exits, so the notification is what shows.
    """
    print(f"fastcopy: {message}", file=sys.stderr)
    notify("fastcopy failed", message)
    sys.exit(1)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd not in ("open", "ui"):
        sys.exit("usage: fastcopy.py open|ui")
    try:
        cmd_open() if cmd == "open" else cmd_ui()
    except KeyboardInterrupt:
        sys.exit(130)
    except (ConfigError, HerdrError, ActionError, OSError) as err:
        fail(str(err))
    except Exception as err:  # noqa: BLE001 - keep the traceback for the log, and say so
        traceback.print_exc()
        fail(f"{type(err).__name__}: {err}")


if __name__ == "__main__":
    main()
