#!/usr/bin/env python3
# hint: derived from fastcopy, a herdr port of tmux-fastcopy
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
"""Path hints for herdr: mark file paths in a pane and open the one you pick in your editor.

A port of tmux-fastcopy (github.com/abhinav/tmux-fastcopy) to a herdr plugin.
Its matching, label generation, keys, colors, actions, and environment follow
tmux-fastcopy; see README.md for the differences.

Two entrypoints, both run by herdr-plugin.toml:

  hint.py open   The plugin action. It reads the focused pane, the other
                     panes in its tab, and the layout, renders the first frame,
                     and opens the "ui" overlay over that pane.
  hint.py ui     The overlay. It redraws the screen as it was, labels the
                     matches in the target pane, and runs the action on the pick.
"""

import json
import os
import re
import select
import signal
import subprocess
import sys
import tempfile
import termios
import time
import traceback
import tty
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import open_in

tomllib = open_in.tomllib  # None on Python < 3.11 without tomli
HerdrError = open_in.HerdrError

# Same defaults as tmux-fastcopy's @fastcopy-regex-* options.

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


# --- Configuration -----------------------------------------------------------


# \w is Unicode, so café/menu.md matches; line and column numbers are ASCII digits.
PATH_REGEX = re.compile(r"(?<![\w/.~@+-])(?:~/|\.{0,2}/)?[\w@.+-]+(?:/[\w@.+-]+)*(?::[0-9]+){0,2}")
INPUTS = ("keys", "mouse")
DECORATIONS = {"underline": "4", "invert": "7", "none": ""}
KEEP = "keep"  # annotation style: the cell's own style, plus the mark color and decoration

SETTINGS = {"input", "mark_color", "mark_decoration", "alphabet", "order"} | open_in.EDITOR_SETTINGS
COLOR_NAMES = {n: i for i, n in enumerate(("black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"))}


def parse_color(value):
    """A color setting as SGR parameters. "none" leaves the text uncolored.

    Accepts names ("green", "bright-green" or "light-green"), 0-255, or "#rrggbb".
    """
    v = str(value).strip().lower().replace(" ", "-").replace("_", "-")
    if v in ("", "none", "default"):
        return STYLE_NORMAL
    if v.startswith("light-"):
        v = "bright-" + v[6:]
    if v in COLOR_NAMES:
        return str(30 + COLOR_NAMES[v])
    if v.startswith("bright-") and v[7:] in COLOR_NAMES:
        return str(90 + COLOR_NAMES[v[7:]])
    if re.fullmatch(r"#[0-9a-f]{6}", v):
        return "38;2;" + ";".join(str(int(v[i : i + 2], 16)) for i in (1, 3, 5))
    if v.isdigit() and int(v) < 256:
        return f"38;5;{int(v)}"
    raise ValueError(f"open-in: unknown color {value!r}")


def load_config():
    """Settings from <plugin config dir>/config.toml.

    Every key is optional. Letters over paths are shown exactly when "keys" is
    an input, and the other panes are always greyed out.
    """
    data = open_in.read_settings()
    unknown = set(data) - SETTINGS
    if unknown:
        raise ValueError(f"open-in: unknown setting(s) {', '.join(sorted(unknown))}")
    inputs = data.get("input", ["mouse"])
    inputs = [inputs] if isinstance(inputs, str) else list(inputs)
    if not inputs or any(i not in INPUTS for i in inputs):
        raise ValueError(f"open-in: input must list one or both of {', '.join(INPUTS)}, not {inputs!r}")
    deco = data.get("mark_decoration", "underline")
    if deco not in DECORATIONS:
        raise ValueError(f"open-in: mark_decoration must be one of {', '.join(DECORATIONS)}, not {deco!r}")
    color = data.get("mark_color")  # unset: the text keeps its own color
    order = data.get("order", "alphabetical")
    if order not in ORDERS:
        raise ValueError(f"open-in: order must be one of {', '.join(ORDERS)}, not {order!r}")
    alphabet = data.get("alphabet", "abcdefghijklmnopqrstuvwxyz")
    # Typed keys are lowercased, and labels need at least two distinct letters.
    if not isinstance(alphabet, str) or len(set(alphabet.lower())) != len(alphabet) or len(alphabet) < 2:
        raise ValueError(f"open-in: alphabet must be two or more different letters, not {alphabet!r}")
    keys = "keys" in inputs
    return {
        "keys": keys,
        "mouse": "mouse" in inputs,
        "editor": open_in.editor_from_settings(data),
        "mark_color": parse_color(color) if color else None,
        "mark_decoration": DECORATIONS[deco],
        "alphabet": alphabet.lower(),
        "order": order,
    }








# --- Matching ----------------------------------------------------------------

_INLINE_FLAGS = re.compile(r"\(\?([imsU]+)\)")














def find_paths(text, cwd):
    """(name, start, end) for each token that is a path to something that exists.

    Checking the disk drops words, versions and URLs, so no strict regex is needed.
    A trailing dot (end of a sentence) is not part of the path.
    """
    found, cache = [], {}
    for m in PATH_REGEX.finditer(text):
        tok = m.group(0)
        end = m.end()
        while tok.endswith("."):
            tok, end = tok[:-1], end - 1
        bare = re.sub(r"(?::\d+){1,2}$", "", tok)
        if not tok or ("/" not in bare and "." not in bare.lstrip(".")):
            continue
        if tok not in cache:
            cache[tok] = open_in.resolve(tok, cwd) is not None
        if cache[tok]:
            found.append(("path", m.start(), end))
    return found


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

    def __init__(self, hints, show_labels=True, mark_color=None, mark_decoration=""):
        self.mark_color, self.mark_decoration = mark_color, mark_decoration
        self.show_labels = show_labels
        self.match_style = KEEP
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
            match_style, label_style = self.match_style, STYLE_LABEL
            if h.selected:
                match_style, label_style = STYLE_SELECTED, STYLE_DESELECT
            shown = h.label.startswith(typed)
            for _, start, end in h.matches:
                if shown and self.show_labels:
                    for i, ch in enumerate(h.label):
                        style = STYLE_LABEL_TYPED if i < len(typed) else label_style
                        anns[start + i] = (style, ch)
                    start += len(h.label)
                for i in range(start, end):
                    anns.setdefault(i, (match_style if shown else STYLE_SKIPPED, None))
        return anns


# --- herdr -------------------------------------------------------------------


def herdr(method, **params):
    """Send one request over herdr's socket API and return its result.

    The socket answers in well under a millisecond; each `herdr` CLI call
    costs about 25 ms to start the binary. Failures raise HerdrError.
    """
    return open_in.herdr_request(method, params)


def read_pane(pane_id, ansi=False):
    fmt = "ansi" if ansi else "text"
    return herdr("pane.read", pane_id=pane_id, source="visible", format=fmt)["read"]["text"].split("\n")


def parse_ansi(lines):
    """Split ANSI text into rows of (char, SGR params) cells.

    Only colors and text attributes (SGR) are kept; cursor moves, hyperlinks and
    other sequences are dropped. The style carries over from row to row.
    """
    sgr, rows = [], []
    for line in lines:
        line = line.rstrip("\r")
        row, i, n = [], 0, len(line)
        while i < n:
            ch = line[i]
            if ch != "\x1b":
                row.append((ch, ";".join(sgr) or STYLE_NORMAL))
                i += 1
                continue
            nxt = line[i + 1 : i + 2]
            if nxt == "[":
                j = i + 2
                while j < n and not ("@" <= line[j] <= "~"):
                    j += 1
                if line[j : j + 1] == "m":
                    params = line[i + 2 : j]
                    if params in ("", "0"):
                        sgr = []
                    else:
                        sgr.append(params)
                i = j + 1
            elif nxt == "]":  # OSC, ends at BEL or ESC \
                j = i + 2
                while j < n and line[j] != "\x07" and line[j : j + 2] != "\x1b\\":
                    j += 1
                i = j + (2 if line[j : j + 1] == "\x1b" else 1)
            else:
                i += 2
        rows.append(row)
    return rows


def herdr_ui_config():
    """The [ui] settings that decide where herdr draws pane borders."""
    path = os.environ.get("HERDR_CONFIG_PATH") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "herdr", "config.toml"
    )
    ui, accent = {}, None
    if tomllib is not None and os.path.exists(path):
        try:  # herdr reports its own config errors; draw with the defaults
            with open(path, "rb") as f:
                data = tomllib.load(f)
        except (OSError, ValueError):
            data = {}
        ui = data.get("ui", {})
        accent = data.get("theme", {}).get("custom", {}).get("accent")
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
        "accent": accent,  # the focused pane's border color, when the theme sets one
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
            # Only the target is redrawn in color; the other panes are greyed out.
            return read_pane(pane_id, ansi=pane_id == target)
        except HerdrError:
            return []

    texts = {pane_id: read_or_blank(pane_id) for pane_id in [target] + [p for p, _, _ in others]}
    try:  # without it, relative paths resolve against the overlay's own cwd
        cwd = herdr("pane.get", pane_id=target)["pane"].get("foreground_cwd")
    except (HerdrError, KeyError, TypeError):
        cwd = None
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
            outlines.append((rel, b, p["pane_id"] == target_id))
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
        if ch < " " or "\x7f" <= ch < "\xa0":  # a tab or BEL would move the cursor or ring
            ch = " "
        w = max(char_width(ch), 1)
        if not (0 <= y < self.rows and 0 <= x and x + w <= self.cols):
            return
        row = self.cells[y]
        # Blank what is left of a wide char this write cuts in half, so the row keeps its width.
        if row[x] is None:
            row[x - 1] = (" ", row[x - 1][1])
        if x + w < self.cols and row[x + w] is None:
            row[x + w] = (" ", STYLE_NORMAL)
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

    def outline(self, rect, borders, style=None):
        """Draw a box like herdr's, merging into junctions where boxes meet."""
        style = style or STYLE_BACKDROP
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
                self.put(x, y, ch, style)

    def render(self):
        out = ["\x1b[?25l"]
        for y, row in enumerate(self.cells):
            out.append(f"\x1b[{y + 1};1H\x1b[0m")
            style = STYLE_NORMAL
            for cell in row:
                if cell is None:
                    continue
                ch, s = cell
                if s != style:
                    out.append(f"\x1b[0;{s}m")
                    style = s
                out.append(ch)
            # No erase-to-end-of-line: the row already covers every column, and
            # after a write to the last column it would erase that character.
            out.append("\x1b[0m")
        return "".join(out)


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


def fit_lines(lines, rows, key=lambda line: line):
    """Trim a pane's lines to the rows the overlay can show.

    A lone pane has no border but the overlay does, so it can be a row short.
    Drop trailing blank rows first, then the oldest rows.
    """
    lines = list(lines)
    while len(lines) > rows and lines and not key(lines[-1]).strip():
        lines.pop()
    return lines[len(lines) - rows :] if len(lines) > rows else lines


def draw(screen, backdrop, origin, lines, selector, hover=None, base=None):
    """Draw the backdrop, then the target pane's text with its labels."""
    screen.cells = [row[:] for row in backdrop]
    screen.hit = {}
    anns = selector.annotations()
    x0, y0 = origin
    idx = 0
    for r, line in enumerate(lines):
        col = 0
        for col_i, ch in enumerate(line):
            own = base[r][col_i] if base else STYLE_NORMAL
            style, overlay = anns.get(idx, (own, None))
            if style == KEEP:
                style = own
                if selector.mark_color:
                    style += ";" + selector.mark_color
                if selector.mark_decoration:
                    style += ";" + selector.mark_decoration
            if hover and hover[0] <= idx < hover[1]:
                style += ";4"  # underline, keeping the cell's own color
            shown = overlay or ch
            w = char_width(ch)
            if w:
                screen.put(x0 + col, y0 + r, shown, style)
                screen.hit[(x0 + col, y0 + r)] = idx
                if overlay and w == 2:
                    screen.put(x0 + col + 1, y0 + r, " ", style)
            col += w
            idx += 1
        idx += 1  # the newline joining this line to the next


# --- Actions -----------------------------------------------------------------




# --- Entrypoints -------------------------------------------------------------


class View:
    """The overlay's screen for one snapshot: backdrop, target text, and labels."""

    def __init__(self, snapshot, config, cols, rows):
        origin, others, outlines = plan_screen(snapshot["layout"], snapshot["target"], snapshot["ui"])
        raw = parse_ansi(snapshot["lines"])
        raw = fit_lines(raw, rows - max(origin[1], 0), key=lambda r: "".join(c for c, _ in r))
        self.lines = ["".join(c for c, _ in r) for r in raw]
        self.base = [[st for _, st in r] for r in raw]
        self.origin = (max(origin[0], 0), max(origin[1], 0))
        text = "\n".join(self.lines)
        matches = find_paths(text, snapshot["cwd"] or os.getcwd())
        hints = generate_hints(config["alphabet"], text, matches, config["order"])
        self.selector = Selector(
            hints,
            show_labels=config["keys"],
            mark_color=config["mark_color"],
            mark_decoration=config["mark_decoration"],
        )
        self.hover = None

        self.screen = Screen(cols, rows)
        for pane_id, o, size in others:
            self.screen.text(o[0], o[1], snapshot["others"].get(pane_id, []), STYLE_BACKDROP, size)
        accent = parse_color(snapshot["ui"].get("accent") or "blue")
        for rect, borders, is_target in outlines:
            if not is_target:
                self.screen.outline(rect, borders)
        for rect, borders, is_target in outlines:
            if is_target:  # drawn apart so it keeps the focus color where it meets the others
                seg, self.screen._seg = getattr(self.screen, "_seg", {}), {}
                self.screen.outline(rect, borders, accent)
                self.screen._seg = seg
        self.backdrop = [row[:] for row in self.screen.cells]

    def match_at(self, x, y):
        """(hint, start, end) of the path drawn at screen cell (x, y), else None."""
        idx = self.screen.hit.get((x, y))
        for h in self.selector.hints:
            for _, start, end in h.matches:
                if idx is not None and start <= idx < end:
                    return h, start, end
        return None

    def set_hover(self, x, y):
        """Highlight the path under the pointer. True if the highlight changed."""
        m = self.match_at(x, y)
        hover = (m[1], m[2]) if m else None
        changed = hover != self.hover
        self.hover = hover
        return changed

    def click(self, x, y):
        """The (text, names, shift) for the path drawn at screen cell (x, y), else None."""
        m = self.match_at(x, y)
        return (m[0].text, ["path"], False) if m else None

    def frame(self):
        draw(self.screen, self.backdrop, self.origin, self.lines, self.selector, self.hover, self.base)
        return self.screen.render()


STALE_SNAPSHOT_SECONDS = 3600


def sweep_snapshots(state_dir):
    """Remove snapshots an overlay never picked up (it failed to start)."""
    cutoff = time.time() - STALE_SNAPSHOT_SECONDS
    for name in os.listdir(state_dir):
        if name.startswith("snapshot-") and name.endswith((".json", ".json.frame")):
            p = os.path.join(state_dir, name)
            try:
                if os.path.getmtime(p) < cutoff:
                    os.remove(p)
            except OSError:
                pass


def save_snapshot(target):
    """Snapshot target's tab and render the overlay's first frame.

    Returns the snapshot's path; the frame is next to it with .frame added.
    Both hold the pane's text, so they are private (0600) and uniquely named.
    Returns None, and saves nothing, when no path on screen exists.
    """
    config = load_config()
    snapshot = take_snapshot(target)
    cols, rows = overlay_size(snapshot["layout"], snapshot["ui"])
    view = View(snapshot, config, cols, rows)
    if not view.selector.hints:
        return None
    frame = view.frame()
    state_dir = os.environ.get("HERDR_PLUGIN_STATE_DIR")
    if state_dir:
        os.makedirs(state_dir, mode=0o700, exist_ok=True)
        sweep_snapshots(state_dir)
    fd, path = tempfile.mkstemp(prefix="snapshot-", suffix=".json", dir=state_dir or None)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(snapshot, f)
        with os.fdopen(os.open(path + ".frame", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(frame)
    except BaseException:
        remove_snapshot(path)
        raise
    return path


def cmd_open():
    """Save a snapshot and first frame, then open the overlay.

    The overlay's command prints the saved frame with cat before Python starts,
    so the overlay never shows up blank.
    """
    target = os.environ.get("HERDR_PANE_ID")
    if not target:
        sys.exit("open-in: no focused pane to copy from")
    path = save_snapshot(target)
    if path is None:
        open_in.notify("No file paths on screen")
        return
    try:
        herdr(
            "plugin.pane.open",
            plugin_id=os.environ.get("HERDR_PLUGIN_ID", "bradleyoesch.open-in"),
            entrypoint="ui",
            env={"OPEN_IN_SNAPSHOT": path},
        )
    except (OSError, HerdrError):
        remove_snapshot(path)
        raise


def remove_snapshot(path):
    for p in (path, path + ".frame"):
        try:
            os.remove(p)
        except FileNotFoundError:
            pass


def _exit_on_signal(signum, _frame):
    raise SystemExit(128 + signum)


class Terminal:
    """Raw mode and mouse reporting, undone on every exit, including SIGTERM and SIGHUP.

    Signals only wake keys() (it yields "resize"), so no handler writes to the
    screen while the main loop is drawing.
    """

    def __init__(self, mouse=True):
        self.mouse = mouse
        self.wake_fd = None

    def __enter__(self):
        self.fd = sys.stdin.fileno()
        self.saved = termios.tcgetattr(self.fd)
        self.wake_fd, self._wake_w = os.pipe()
        os.set_blocking(self._wake_w, False)
        self._old_wakeup = signal.set_wakeup_fd(self._wake_w)
        self._old_handlers = {
            signal.SIGWINCH: signal.signal(signal.SIGWINCH, lambda *_: None),
            signal.SIGTERM: signal.signal(signal.SIGTERM, _exit_on_signal),
            signal.SIGHUP: signal.signal(signal.SIGHUP, _exit_on_signal),
        }
        tty.setraw(self.fd)
        if self.mouse:
            sys.stdout.write("\x1b[?1003h\x1b[?1006h")  # report clicks and hover, SGR encoding
            sys.stdout.flush()
        return self

    def __exit__(self, *exc):
        try:
            sys.stdout.write("\x1b[?1006l\x1b[?1003l\x1b[0m\x1b[?25h")
            sys.stdout.flush()
        finally:
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.saved)
            signal.set_wakeup_fd(self._old_wakeup)
            for sig, handler in self._old_handlers.items():
                signal.signal(sig, handler)
            os.close(self.wake_fd)
            os.close(self._wake_w)
            self.wake_fd = None

    def wait_for_key(self):
        """The next key or click, skipping pointer motion; None if input closed."""
        for key in self.keys():
            if key != "resize" and not (isinstance(key, tuple) and key[0] == "move"):
                return key
        return None

    def keys(self):
        """Yield keys: one character, or a name like "esc", "tab", "enter".

        Also yields ("click", x, y), ("move", x, y), and "resize" when a signal
        arrived (SIGWINCH).
        """
        buf = b""
        while True:
            if self.wake_fd is not None:
                ready = select.select([self.fd, self.wake_fd], [], [])[0]
                if self.wake_fd in ready:
                    os.read(self.wake_fd, 64)
                    yield "resize"
                if self.fd not in ready:
                    continue
            chunk = os.read(self.fd, 64)
            if not chunk:  # the overlay's input closed
                return
            buf += chunk
            while buf:
                b = buf[0]
                if b == 0x1B:
                    if len(buf) == 1 and not select.select([self.fd], [], [], 0.03)[0]:
                        buf = b""
                        yield "esc"
                        continue
                    if len(buf) == 1:
                        buf += os.read(self.fd, 64)
                        if len(buf) == 1:
                            return
                    if buf[:3] == b"\x1b[<":
                        end = next((i for i, c in enumerate(buf) if c in b"Mm"), None)
                        if end is None:
                            more = os.read(self.fd, 64)
                            if not more:
                                return
                            buf += more
                            continue
                        final, seq, buf = chr(buf[end]), buf[3:end].decode("ascii", "replace"), buf[end + 1 :]
                        try:
                            b, x, y = (int(n) for n in seq.split(";"))
                        except ValueError:
                            continue
                        # Left press only: ignore releases, motion, wheel and the
                        # modifier bits (4 shift, 8 alt, 16 ctrl).
                        if final == "M" and b & 0b1100011 == 0:
                            yield ("click", x - 1, y - 1)
                        elif b & 32 and not b & 64:  # motion, with or without a button
                            yield ("move", x - 1, y - 1)
                        continue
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


def cmd_ui():
    path = os.environ.get("OPEN_IN_SNAPSHOT")
    if not path:
        raise ValueError("OPEN_IN_SNAPSHOT is not set; open the overlay with the hint action")
    try:
        with open(path) as f:
            snapshot = json.load(f)
    finally:
        remove_snapshot(path)
    config = load_config()
    cols, rows = os.get_terminal_size()
    view = View(snapshot, config, cols, rows)
    selector = view.selector

    def redraw(*_):
        sys.stdout.write(view.frame())
        sys.stdout.flush()

    selection = None
    with Terminal(mouse=config["mouse"]) as term:
        redraw()
        for key in term.keys():
            if key in ("esc", "ctrl-c"):
                break
            if key == "resize":
                size = os.get_terminal_size()
                if size == (cols, rows):
                    continue
                cols, rows = size
                typed = selector.input
                view = View(snapshot, config, cols, rows)
                selector = view.selector
                selector.input = typed
            elif isinstance(key, tuple) and key[0] == "move":
                if not view.set_hover(key[1], key[2]):
                    continue  # still over the same path: nothing to redraw
            elif isinstance(key, tuple):
                selection = view.click(key[1], key[2])
            elif key == "backspace":
                selector.backspace()
            elif key == "tab":
                selection = selector.tab()
            elif key == "enter":
                selection = selector.enter()
            elif len(key) == 1 and config["keys"]:
                selection = selector.feed(key)
                if selection:
                    selection = (selection[0], selection[1], False)
            if selection:
                break
            redraw()

        if selection:
            try:
                found = open_in.resolve(selection[0], snapshot["cwd"] or os.getcwd())
                if not found:
                    raise OSError(f"no such file: {selection[0]}")
                open_in.open_in_editor(*found, template=config["editor"])
            except (OSError, ValueError, subprocess.SubprocessError) as err:
                msg = str(err)[len("open-in: "):] if str(err).startswith("open-in: ") else str(err)
                sys.stdout.write(
                    f"\x1b[{rows};1H\x1b[0;{STYLE_ERROR}m open-in: {msg} (any key) \x1b[0m\x1b[K"
                )
                sys.stdout.flush()
                term.wait_for_key()  # pointer motion must not dismiss it


def main():
    """Run a command. Errors end as one line on stderr (the plugin log for `open`)
    and a herdr notification, since the overlay closes and takes its output along."""
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd not in ("open", "ui"):
        sys.exit("usage: hint.py open|ui")
    try:
        cmd_open() if cmd == "open" else cmd_ui()
    except (HerdrError, ValueError, OSError) as err:
        msg = str(err) if str(err).startswith("open-in:") else f"open-in: {err}"
        print(msg, file=sys.stderr)
        open_in.notify(msg)
        sys.exit(1)
    except Exception as err:
        traceback.print_exc()
        open_in.notify(f"open-in: {type(err).__name__}: {err}")
        sys.exit(1)


if __name__ == "__main__":
    main()
