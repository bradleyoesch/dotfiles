# Tests for fastcopy, a herdr plugin ported from tmux-fastcopy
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

"""Tests for fastcopy.py. Run: python3 -m unittest -v test_fastcopy (from this directory)."""

import contextlib
import io
import json
import os
import re
import socket
import stat
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import fastcopy as fc

HERE = os.path.dirname(os.path.abspath(__file__))
needs_toml = unittest.skipIf(fc.tomllib is None, "needs Python 3.11+ or the tomli package")


def write_config(text):
    """Write text to a temporary TOML file and return its path; the caller deletes it."""
    with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
        f.write(text)
    return f.name


def labels(alphabet, freqs):
    return ["".join(alphabet[i] for i in label) for label in fc.huffman_labels(len(alphabet), freqs)]


class HuffmanLabelsTest(unittest.TestCase):
    # Expected labels copied from go.abhg.dev/algorithm/huffman's huffman_test.go.
    def test_matches_upstream(self):
        cases = [
            ("ab", [], []),
            ("ab", [1], ["a"]),
            ("ab", [1, 1, 1, 1, 1], ["aa", "bbb", "ba", "bba", "ab"]),
            (
                "abcd",
                [10, 12, 7, 8, 32, 1, 17, 18],
                ["dc", "dd", "dbb", "da", "c", "dba", "a", "b"],
            ),
            ("abcd", [5, 4, 3, 2, 1], ["d", "c", "a", "bb", "ba"]),
            ("abcd", [50, 25, 12, 6], ["d", "c", "b", "a"]),
        ]
        for alphabet, freqs, want in cases:
            with self.subTest(alphabet=alphabet, freqs=freqs):
                self.assertEqual(labels(alphabet, freqs), want)

    def test_prefix_free(self):
        got = labels("asdf", [1] * 200)
        self.assertEqual(len(set(got)), 200)
        for a in got:
            for b in got:
                if a != b:
                    self.assertFalse(b.startswith(a), (a, b))


class GenerateHintsTest(unittest.TestCase):
    # From tmux-fastcopy's internal/fastcopy/hint_test.go.
    def test_multiple_matches(self):
        text = "foo bar baz qux"
        matches = [("p", 0, 3), ("q", 4, 6), ("r", 8, 10), ("s", 13, 15)]
        got = [
            (h.label, h.text, h.matches)
            for h in fc.generate_hints("abc", text, matches, "alphabetical")
        ]
        self.assertEqual(
            got,
            [
                ("c", "ba", [("q", 4, 6), ("r", 8, 10)]),
                ("a", "foo", [("p", 0, 3)]),
                ("b", "ux", [("s", 13, 15)]),
            ],
        )

    def screen_labels(self, order, alphabet="abcdefghijklmnopqrstuvwxyz"):
        # The three matches from a real screen: alphabetical order labels them a, c, b.
        text = "see 38d666f\nedit config/herdr/config.toml\nsession dce94d0d"
        matches = fc.find_matches(text, fc.compile_regexes(fc.DEFAULT_REGEXES))
        return [(h.label, h.text) for h in fc.generate_hints(alphabet, text, matches, order)]

    def test_alphabetical_is_the_default(self):
        text = "x"
        self.assertEqual(
            fc.generate_hints("ab", text, [("n", 0, 1)])[0].label,
            fc.generate_hints("ab", text, [("n", 0, 1)], "alphabetical")[0].label,
        )
        self.assertEqual(fc.load_config("/nonexistent")["order"], "alphabetical")

    def test_top_down_labels_in_reading_order(self):
        self.assertEqual(
            self.screen_labels("top-down"),
            [("a", "38d666f"), ("b", "config/herdr/config.toml"), ("c", "dce94d0d")],
        )

    def test_bottom_up_labels_from_the_bottom(self):
        self.assertEqual(
            self.screen_labels("bottom-up"),
            [("a", "dce94d0d"), ("b", "config/herdr/config.toml"), ("c", "38d666f")],
        )

    def test_alphabetical_matches_tmux_fastcopy(self):
        self.assertEqual(
            self.screen_labels("alphabetical"),
            [("a", "38d666f"), ("c", "config/herdr/config.toml"), ("b", "dce94d0d")],
        )

    def test_repeats_use_first_appearance_top_down_and_last_bottom_up(self):
        text = "aaaa bbbb aaaa cccc"
        matches = fc.find_matches(text, fc.compile_regexes({"w": r"\w{4}"}))
        top = [(h.label, h.text) for h in fc.generate_hints("xyz", text, matches, "top-down")]
        self.assertEqual(top, [("x", "aaaa"), ("y", "bbbb"), ("z", "cccc")])
        bottom = [(h.label, h.text) for h in fc.generate_hints("xyz", text, matches, "bottom-up")]
        self.assertEqual(bottom, [("x", "cccc"), ("y", "aaaa"), ("z", "bbbb")])

    def test_short_labels_go_first_when_letters_run_out(self):
        text = " ".join(f"w{i:03d}" for i in range(5))
        matches = fc.find_matches(text, fc.compile_regexes({"w": r"w\d{3}"}))
        got = [h.label for h in fc.generate_hints("ab", text, matches, "top-down")]
        self.assertEqual(got, sorted(got, key=lambda label: (len(label), label)))
        for a in got:
            self.assertFalse(any(b != a and b.startswith(a) for b in got), got)

    @needs_toml
    def test_unknown_order_is_rejected(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
            f.write("order = 'sideways'\n")
        try:
            with self.assertRaises(ValueError):
                fc.load_config(f.name)
        finally:
            os.unlink(f.name)


class MatchingTest(unittest.TestCase):
    def match_texts(self, regexes, text):
        found = fc.find_matches(text, fc.compile_regexes(regexes))
        return [(name, text[s:e]) for name, s, e in found]

    def test_capture_group_selects_first_group(self):
        self.assertEqual(self.match_texts({"x": "a(b|c)"}, "foo ab bar ac"), [("x", "b"), ("x", "c")])
        self.assertEqual(self.match_texts({"x": "a(?:b|c)"}, "foo ab bar ac"), [("x", "ab"), ("x", "ac")])

    def test_overlaps_keep_earliest_then_longest(self):
        got = self.match_texts({"short": "abc", "long": "abcdef", "later": "cdefgh"}, "abcdefgh")
        self.assertEqual(got, [("long", "abcdef")])

    def test_gitfile_regex_from_tmux_conf(self):
        regex = r"(?:new file|modified|deleted|renamed|copied|typechange):\s+(\S+)"
        got = self.match_texts({"gitfile": regex}, "\tmodified:   config/herdr/config.toml\n")
        self.assertEqual(got, [("gitfile", "config/herdr/config.toml")])

    def test_defaults(self):
        text = (
            "38d666f see /usr/local/bin/foo 10.0.0.12 #ff8800 0xDEADbeef 2026-12-15 "
            "123e4567-e89b-12d3-a456-426614174000 12345"
        )
        got = self.match_texts(fc.DEFAULT_REGEXES, text)
        self.assertEqual(
            got,
            [
                ("gitsha", "38d666f"),
                ("path", "/usr/local/bin/foo"),
                ("ipv4", "10.0.0.12"),
                ("hexcolor", "#ff8800"),
                ("hexaddr", "0xDEADbeef"),
                ("isodate", "2026-12-15"),
                ("uuid", "123e4567-e89b-12d3-a456-426614174000"),
                ("int", "12345"),
            ],
        )

    def test_mid_pattern_flags_become_scoped(self):
        self.assertEqual(fc.go_regex_to_python(r"\b(?i)0x[0-9a-f]{2,}\b"), r"\b(?i:0x[0-9a-f]{2,}\b)")
        self.assertEqual(fc.go_regex_to_python(r"(?i)abc"), r"(?i)abc")
        self.assertEqual(fc.go_regex_to_python(r"(x(?i)y)z"), r"(x(?i:y))z")
        self.assertEqual(fc.go_regex_to_python(r"\(?i)"), r"\(?i)")
        re.compile(fc.go_regex_to_python(r"a(?i)b(?s)c"))

    def test_leading_ungreedy_flag_is_dropped(self):
        # Python reads (?U) as an unknown flag; Go's ungreedy flag has no Python form.
        self.assertEqual(fc.go_regex_to_python(r"(?U)a+"), r"a+")
        self.assertEqual(fc.go_regex_to_python(r"(?iU)a+"), r"(?i)a+")
        self.assertEqual(self.match_texts({"x": r"(?U)a+"}, "baa"), [("x", "aa")])

    def test_empty_matches_are_skipped(self):
        # A regex that can match nothing, like \d*, would label empty text.
        self.assertEqual(self.match_texts({"d": r"\d*"}, "ab 12"), [("d", "12")])
        self.assertEqual(self.match_texts({"d": r"x(\d*)"}, "x x1"), [("d", "1")])


class ConfigTest(unittest.TestCase):
    @needs_toml
    def test_overrides_add_and_remove_regexes(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
            f.write("action = 'cat'\nalphabet = 'asdf'\n[regex]\nisodate = ''\nphab = '\\bD\\d{3,}\\b'\n")
        try:
            cfg = fc.load_config(f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual(cfg["action"], "cat")
        self.assertEqual(cfg["alphabet"], "asdf")
        self.assertNotIn("isodate", cfg["regexes"])
        self.assertEqual(cfg["regexes"]["phab"], r"\bD\d{3,}\b")
        self.assertIn("gitsha", cfg["regexes"])

    def test_missing_file_uses_defaults(self):
        cfg = fc.load_config("/nonexistent/config.toml")
        self.assertEqual(cfg["alphabet"], fc.DEFAULT_ALPHABET)
        self.assertEqual(cfg["shift_action"], "")

    def assert_config_error(self, text, *fragments):
        path = write_config(text)
        try:
            with self.assertRaises(fc.ConfigError) as ctx:
                fc.load_config(path)
        finally:
            os.unlink(path)
        for fragment in fragments:
            self.assertIn(fragment, str(ctx.exception))
        return ctx.exception

    @needs_toml
    def test_bad_toml_names_the_file(self):
        err = self.assert_config_error("action = 'pbcopy\n", ".toml:")
        self.assertIsInstance(err, ValueError)

    @needs_toml
    def test_wrong_types_are_errors(self):
        self.assert_config_error("alphabet = 5\n", "alphabet")
        self.assert_config_error("action = ['pbcopy']\n", "action")
        self.assert_config_error("order = 1\n", "order")
        self.assert_config_error("regex = 'x'\n", "regex")
        self.assert_config_error("[regex]\nfoo = 1\n", "foo")

    @needs_toml
    def test_unbalanced_quotes_in_action_are_errors(self):
        self.assert_config_error("action = \"sh -c 'echo\"\n", "action")
        self.assert_config_error("shift_action = \"'x\"\n", "shift_action")

    @needs_toml
    def test_alphabet_must_be_typeable(self):
        self.assert_config_error("alphabet = 'aa'\n", "alphabet")
        self.assert_config_error("alphabet = 'aA'\n", "alphabet")
        self.assert_config_error('alphabet = "a\\tb"\n', "alphabet")  # a tab

    @needs_toml
    def test_uppercase_alphabet_is_lowercased(self):
        # Typed keys are lowercased (uppercase means shift), so uppercase labels could never match.
        path = write_config("alphabet = 'ASDF'\n")
        try:
            self.assertEqual(fc.load_config(path)["alphabet"], "asdf")
        finally:
            os.unlink(path)

    @needs_toml
    def test_user_config_in_dotfiles_loads(self):
        path = os.path.join(HERE, "..", "..", "fastcopy.toml")
        if not os.path.exists(path):
            self.skipTest("not in the dotfiles repo")
        cfg = fc.load_config(path)
        self.assertEqual(cfg["order"], "top-down")
        fc.compile_regexes(cfg["regexes"])

    @needs_toml
    def test_bad_herdr_config_falls_back_to_defaults(self):
        path = write_config("[ui\n")
        try:
            with mock.patch.dict(os.environ, {"HERDR_CONFIG_PATH": path}):
                with contextlib.redirect_stderr(io.StringIO()) as err:
                    ui = fc.herdr_ui_config()
        finally:
            os.unlink(path)
        self.assertEqual(ui["borders"], "auto")
        self.assertIn("fastcopy:", err.getvalue())

    @needs_toml
    def test_non_table_ui_falls_back_to_defaults(self):
        path = write_config("ui = 3\n")
        try:
            with mock.patch.dict(os.environ, {"HERDR_CONFIG_PATH": path}):
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(fc.herdr_ui_config()["borders"], "auto")
        finally:
            os.unlink(path)


class SelectorTest(unittest.TestCase):
    def selector(self):
        text = "aaaaaaa bbbbbbb aaaaaaa"
        matches = fc.find_matches(text, fc.compile_regexes({"w": r"\w{7}"}))
        return fc.Selector(fc.generate_hints("ab", text, matches, "alphabetical"))

    def test_label_picks_text(self):
        s = self.selector()
        self.assertEqual({h.text: h.label for h in s.hints}, {"aaaaaaa": "b", "bbbbbbb": "a"})
        self.assertEqual(s.feed("b"), ("aaaaaaa", ["w"], False))

    def test_uppercase_is_shift(self):
        self.assertEqual(self.selector().feed("A"), ("bbbbbbb", ["w"], True))

    def test_multi_select_joins_with_spaces(self):
        s = self.selector()
        self.assertIsNone(s.tab())
        self.assertIsNone(s.feed("a"))
        self.assertIsNone(s.feed("b"))
        self.assertIsNone(s.feed("a"))  # picking again unpicks
        self.assertIsNone(s.feed("a"))
        self.assertEqual(s.enter(), ("aaaaaaa bbbbbbb", ["w"], False))

    def test_annotations_show_typed_prefix(self):
        text = "x " + " ".join(f"{i:07d}" for i in range(30))
        matches = fc.find_matches(text, fc.compile_regexes({"int": r"\d{4,}"}))
        s = fc.Selector(fc.generate_hints("ab", text, matches))
        h = s.hints[0]
        start = h.matches[0][1]
        s.feed(h.label[0])
        anns = s.annotations()
        self.assertEqual(anns[start], (fc.STYLE_LABEL_TYPED, h.label[0]))
        self.assertEqual(anns[start + 1], (fc.STYLE_LABEL, h.label[1]))
        other = next(o for o in s.hints if not o.label.startswith(h.label[0]))
        self.assertEqual(anns[other.matches[0][1]], (fc.STYLE_SKIPPED, None))


class GeometryTest(unittest.TestCase):
    ui = {"borders": "auto", "outer_borders": True, "gaps": True}

    def layout(self, panes, zoomed=False):
        return {
            "area": {"x": 0, "y": 0, "width": 219, "height": 59},
            "zoomed": zoomed,
            "panes": [
                {"pane_id": pid, "rect": {"x": x, "y": y, "width": w, "height": h}}
                for pid, (x, y, w, h) in panes
            ],
        }

    def test_side_by_side_panes_keep_their_columns(self):
        layout = self.layout([("L", (0, 0, 110, 59)), ("R", (110, 0, 109, 59))])
        self.assertEqual(fc.plan_screen(layout, "L", self.ui)[0], (0, 0))
        target, others, outlines = fc.plan_screen(layout, "R", self.ui)
        self.assertEqual(target, (110, 0))
        self.assertEqual(others, [("L", (0, 0), (108, 57))])
        self.assertEqual(len(outlines), 2)

    def test_lone_pane_is_one_cell_up_and_left(self):
        layout = self.layout([("A", (0, 0, 219, 59))])
        self.assertEqual(fc.plan_screen(layout, "A", self.ui), ((-1, -1), [], []))

    def test_zoomed_pane_lines_up(self):
        layout = self.layout([("A", (0, 0, 110, 59)), ("B", (110, 0, 109, 59))], zoomed=True)
        self.assertEqual(fc.plan_screen(layout, "B", self.ui), ((0, 0), [], []))

    def test_overlay_size_matches_herdr(self):
        # Measured: a 219x59 tab gives a 216x57 overlay (borders, then the scrollbar gutter).
        layout = self.layout([("L", (0, 0, 110, 59)), ("R", (110, 0, 109, 59))])
        self.assertEqual(fc.overlay_size(layout, dict(self.ui, scrollbars=True)), (216, 57))
        self.assertEqual(fc.overlay_size(layout, dict(self.ui, scrollbars=False)), (217, 57))

    def test_fit_lines_drops_blank_rows_then_oldest(self):
        self.assertEqual(fc.fit_lines(["a", "b", "", ""], 2), ["a", "b"])
        self.assertEqual(fc.fit_lines(["a", "b", "c"], 2), ["b", "c"])


class DrawTest(unittest.TestCase):
    def test_label_overlays_start_of_match(self):
        lines = ["see 38d666f now"]
        text = "\n".join(lines)
        s = fc.Selector(fc.generate_hints("ab", text, fc.find_matches(text, fc.compile_regexes(fc.DEFAULT_REGEXES))))
        screen = fc.Screen(20, 2)
        fc.draw(screen, [row[:] for row in screen.cells], (1, 1), lines, s)
        row = "".join(c[0] for c in screen.cells[1] if c)
        self.assertEqual(row, " see a8d666f now    ")
        self.assertEqual(screen.cells[1][5], ("a", fc.STYLE_LABEL))
        self.assertEqual(screen.cells[1][6], ("8", fc.STYLE_MATCH))

    def test_render_keeps_the_last_column(self):
        screen = fc.Screen(3, 1)
        screen.text(0, 0, ["abc"], fc.STYLE_NORMAL)
        out = screen.render()
        self.assertIn("abc", out)
        self.assertNotIn("\x1b[K", out)

    def test_wide_chars_advance_two_columns(self):
        screen = fc.Screen(10, 1)
        screen.text(0, 0, ["日本x"], fc.STYLE_NORMAL)
        self.assertEqual(screen.cells[0][:5], [("日", "0"), None, ("本", "0"), None, ("x", "0")])

    def test_narrow_char_over_wide_char_clears_its_other_half(self):
        # A dangling half would drop or add a column and shift the rest of the row.
        screen = fc.Screen(4, 1)
        screen.put(0, 0, "日", fc.STYLE_NORMAL)
        screen.put(0, 0, "x", fc.STYLE_NORMAL)
        self.assertEqual([c[0] for c in screen.cells[0]], ["x", " ", " ", " "])
        screen.put(0, 0, "日", fc.STYLE_NORMAL)
        screen.put(1, 0, "y", fc.STYLE_NORMAL)
        self.assertEqual([c[0] for c in screen.cells[0]], [" ", "y", " ", " "])
        screen.put(1, 0, "日", fc.STYLE_NORMAL)
        screen.put(0, 0, "本", fc.STYLE_NORMAL)
        self.assertEqual([c and c[0] for c in screen.cells[0]], ["本", None, " ", " "])

    def test_control_chars_are_not_sent_to_the_terminal(self):
        screen = fc.Screen(8, 1)
        screen.text(0, 0, ["a\x1b]0;x\x07\tb"], fc.STYLE_NORMAL)
        drawn = "".join(c[0] for c in screen.cells[0])
        self.assertEqual(drawn, "a ]0;x  b"[:8])
        self.assertFalse(any(ord(ch) < 0x20 for ch in drawn))

    def test_render_clips_to_a_smaller_terminal(self):
        screen = fc.Screen(5, 3)
        screen.text(0, 0, ["abcde", "fg日h", "ijklm"], fc.STYLE_NORMAL)
        out = screen.render(3, 2)
        self.assertEqual(re.findall(r"\x1b\[(\d+);1H", out), ["1", "2"])
        plain = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", out)
        self.assertEqual(plain, "abcfg")

    def test_painter_defers_a_redraw_that_arrives_mid_draw(self):
        # SIGWINCH can arrive during a write; a nested write raises RuntimeError on a buffered stream.
        writes = []

        def write(frame):
            if not writes:
                painter()  # what the signal handler does
            writes.append(frame)

        painter = fc.Painter(lambda: "frame", write)
        painter()
        self.assertEqual(writes, ["frame", "frame"])

    def test_status_line_fits_one_row(self):
        line = fc.status_line("boom\nsecond   line\twith tabs", 20)
        self.assertNotIn("\n", line)
        self.assertLessEqual(len(line), 19)
        self.assertTrue(line.startswith("boom second line"))

    def test_outline_merges_junctions(self):
        screen = fc.Screen(6, 3)
        all_ = fc.ALL
        screen.outline({"x": 0, "y": 0, "width": 4, "height": 3}, all_)
        screen.outline({"x": 3, "y": 0, "width": 3, "height": 3}, all_)
        self.assertEqual("".join(c[0] for c in screen.cells[0]), "┌──┬─┐")


class ActionTest(unittest.TestCase):
    def test_placeholder_and_stdin(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "out")
            fc.run_action(f"sh -c 'cat > {out}'", ("hello", ["x"], False), d, "w1:p1")
            with open(out) as f:
                self.assertEqual(f.read(), "hello")
            fc.run_action(
                f"sh -c 'printf \"%s|%s|%s\" \"$1\" \"$FASTCOPY_REGEX_NAME\" \"$FASTCOPY_TARGET_PANE_ID\" > {out}' sh {{}}",
                ("a b", ["path", "int"], False),
                d,
                "w1:p1",
            )
            with open(out) as f:
                self.assertEqual(f.read(), "a b|path int|w1:p1")

    def test_background_child_does_not_hang(self):
        # xclip and xsel fork a child that keeps serving the clipboard with the parent's stdout.
        start = time.monotonic()
        fc.run_action("sh -c 'sleep 3 & echo hi; echo err >&2'", ("x", [], False), None, "p")
        self.assertLess(time.monotonic() - start, 2)

    def test_placeholder_action_gets_empty_stdin(self):
        # The overlay's terminal is in raw mode; an action must not read keys from it.
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "out")
            fc.run_action(f"sh -c 'cat > {out}' sh {{}}", ("x", [], False), d, "p")
            with open(out) as f:
                self.assertEqual(f.read(), "")

    def test_failures_raise_action_error(self):
        with self.assertRaises(fc.ActionError) as ctx:
            fc.run_action("sh -c 'echo nope >&2; exit 3'", ("x", [], False), None, "p")
        self.assertIn("nope", str(ctx.exception))
        self.assertIn("3", str(ctx.exception))
        with self.assertRaises(fc.ActionError) as ctx:
            fc.run_action("/nonexistent/fastcopy-test-cmd", ("x", [], False), None, "p")
        self.assertIn("/nonexistent/fastcopy-test-cmd", str(ctx.exception))
        with self.assertRaises(fc.ActionError):
            fc.run_action("sh -c 'unbalanced", ("x", [], False), None, "p")

    def test_slow_action_times_out(self):
        with mock.patch.object(fc, "ACTION_TIMEOUT", 0.3):
            start = time.monotonic()
            with self.assertRaises(fc.ActionError) as ctx:
                fc.run_action("sleep 5", ("x", [], False), None, "p")
        self.assertLess(time.monotonic() - start, 3)
        self.assertIn("timed out", str(ctx.exception))


class FakeHerdr:
    """A Unix socket that answers each request with reply(request), or never if reply is None."""

    def __init__(self, reply):
        self.reply = reply
        self.requests = []
        self.dir = tempfile.mkdtemp(dir="/tmp")
        self.path = os.path.join(self.dir, "s")
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(self.path)
        self.server.listen(4)
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            with conn:
                buf = b""
                while not buf.endswith(b"\n"):
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    buf += chunk
                request = json.loads(buf)
                self.requests.append(request)
                if self.reply is None:
                    time.sleep(2)
                    continue
                conn.sendall(self.reply(request))

    def close(self):
        self.server.close()
        os.unlink(self.path)
        os.rmdir(self.dir)


class HerdrClientTest(unittest.TestCase):
    def call(self, reply, method="pane.get", **params):
        server = FakeHerdr(reply)
        try:
            with mock.patch.dict(os.environ, {"HERDR_SOCKET_PATH": server.path}):
                return fc.herdr(method, **params), server.requests
        finally:
            server.close()

    def test_returns_result(self):
        result, requests = self.call(lambda r: b'{"id":"fastcopy","result":{"ok":1}}\n', pane_id="p1")
        self.assertEqual(result, {"ok": 1})
        self.assertEqual(requests[0]["params"], {"pane_id": "p1"})

    def test_errors_become_herdr_errors(self):
        for reply in (
            lambda r: b'{"error":{"message":"no such pane"}}\n',
            lambda r: b'{"error":"plain string"}\n',
            lambda r: b"",
            lambda r: b"not json\n",
        ):
            with self.subTest(reply=reply(None)):
                with self.assertRaises(fc.HerdrError):
                    self.call(reply)

    def test_no_reply_times_out(self):
        with mock.patch.object(fc, "HERDR_TIMEOUT", 0.2):
            with self.assertRaises(fc.HerdrError) as ctx:
                self.call(None)
        self.assertIn("pane.get", str(ctx.exception))

    def test_missing_socket_is_a_herdr_error(self):
        env = {k: v for k, v in os.environ.items() if k != "HERDR_SOCKET_PATH"}
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaises(fc.HerdrError):
                fc.herdr("pane.get")
        with mock.patch.dict(os.environ, {"HERDR_SOCKET_PATH": "/nonexistent/herdr.sock"}):
            with self.assertRaises(fc.HerdrError):
                fc.herdr("pane.get")


def fake_snapshot(lines):
    return {
        "target": "A",
        "cwd": None,
        "layout": {
            "area": {"x": 0, "y": 0, "width": 40, "height": 10},
            "zoomed": False,
            "panes": [{"pane_id": "A", "rect": {"x": 0, "y": 0, "width": 40, "height": 10}}],
        },
        "ui": {"borders": "auto", "outer_borders": True, "gaps": True, "scrollbars": True},
        "lines": lines,
        "others": {},
    }


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        env = {"HERDR_PLUGIN_STATE_DIR": self.dir, "FASTCOPY_CONFIG": "/nonexistent/config.toml"}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        for name in os.listdir(self.dir):
            os.remove(os.path.join(self.dir, name))
        os.rmdir(self.dir)

    def save(self, lines):
        with mock.patch.object(fc, "take_snapshot", lambda target: fake_snapshot(lines)):
            return fc.save_snapshot("A")

    def test_files_are_private_and_unique(self):
        a = self.save(["see 38d666f"])
        b = self.save(["see 38d666f"])
        self.assertNotEqual(a, b)
        for path in (a, a + ".frame"):
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600, path)
        with open(a + ".frame", encoding="utf-8") as f:
            self.assertIn("8d666f", f.read())

    def test_render_failure_leaves_no_files(self):
        with mock.patch.object(fc, "View", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.save(["see 38d666f"])
        self.assertEqual(os.listdir(self.dir), [])

    def test_nothing_to_label_saves_nothing(self):
        self.assertIsNone(self.save(["", "  plain words only"]))
        self.assertEqual(os.listdir(self.dir), [])

    def test_stale_snapshots_are_removed(self):
        old = os.path.join(self.dir, "fastcopy-snapshot-old.json")
        for p in (old, old + ".frame"):
            with open(p, "w") as f:
                f.write("{}")
            os.utime(p, (0, 0))
        keep = os.path.join(self.dir, "other-file")
        with open(keep, "w") as f:
            f.write("x")
        os.utime(keep, (0, 0))
        path = self.save(["see 38d666f"])
        self.assertEqual(sorted(os.listdir(self.dir)), sorted([os.path.basename(path), os.path.basename(path) + ".frame", "other-file"]))

    def test_load_removes_files_even_when_unreadable(self):
        path = os.path.join(self.dir, "fastcopy-snapshot-bad.json")
        for p in (path, path + ".frame"):
            with open(p, "w") as f:
                f.write("{not json")
        with self.assertRaises(ValueError):
            fc.load_snapshot(path)
        self.assertEqual(os.listdir(self.dir), [])

    def test_open_with_nothing_to_label_notifies_instead(self):
        with mock.patch.dict(os.environ, {"HERDR_PANE_ID": "A"}), mock.patch.object(
            fc, "save_snapshot", return_value=None
        ), mock.patch.object(fc, "notify") as notify, mock.patch.object(fc, "herdr") as herdr:
            fc.cmd_open()
        notify.assert_called_once()
        herdr.assert_not_called()


class TerminalTest(unittest.TestCase):
    def keys(self, data):
        r, w = os.pipe()
        os.write(w, data)
        os.close(w)
        term = fc.Terminal()
        term.fd = r
        try:
            return list(term.keys())
        finally:
            os.close(r)

    def test_keys_stop_at_end_of_input(self):
        # Without this, a closed terminal spins the overlay at 100% CPU.
        self.assertEqual(self.keys(b"ab\t\r\x7f\x03"), ["a", "b", "tab", "enter", "backspace", "ctrl-c"])

    def test_escape_sequences_are_skipped(self):
        self.assertEqual(self.keys(b"\x1b[Ax\x1bOBy"), ["x", "y"])


class MainTest(unittest.TestCase):
    def run_main(self, cmd, error):
        with mock.patch.object(sys, "argv", ["fastcopy.py", cmd]), mock.patch.object(
            fc, "cmd_" + cmd, side_effect=error
        ), mock.patch.object(fc, "notify") as notify, contextlib.redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(SystemExit) as ctx:
                fc.main()
        return ctx.exception.code, err.getvalue(), notify

    def test_known_errors_print_one_line_and_notify(self):
        code, err, notify = self.run_main("open", fc.ConfigError("config.toml: bad alphabet"))
        self.assertEqual(code, 1)
        self.assertEqual(err, "fastcopy: config.toml: bad alphabet\n")
        notify.assert_called_once()
        self.assertIn("bad alphabet", " ".join(map(str, notify.call_args[0])))

    def test_unexpected_errors_keep_the_traceback(self):
        code, err, notify = self.run_main("ui", KeyError("lines"))
        self.assertEqual(code, 1)
        self.assertIn("Traceback", err)
        notify.assert_called_once()

    def test_ctrl_c_exits_quietly(self):
        code, err, notify = self.run_main("ui", KeyboardInterrupt())
        self.assertEqual(code, 130)
        self.assertEqual(err, "")
        notify.assert_not_called()

    def test_notify_never_raises(self):
        with mock.patch.object(fc, "herdr", side_effect=fc.HerdrError("down")):
            fc.notify("fastcopy", "x" * 1000)


class ManifestTest(unittest.TestCase):
    @needs_toml
    def test_manifest_is_valid(self):
        with open(os.path.join(HERE, "herdr-plugin.toml"), "rb") as f:
            manifest = fc.tomllib.load(f)
        for key in ("id", "name", "version", "min_herdr_version"):
            self.assertTrue(manifest.get(key), key)
        self.assertRegex(manifest["id"], r"^[A-Za-z0-9.:_-]+$")
        self.assertRegex(manifest["version"], r"^\d+\.\d+\.\d+$")
        entries = manifest.get("actions", []) + manifest.get("panes", [])
        self.assertEqual({e["id"] for e in entries}, {"open", "ui"})
        for entry in entries:
            self.assertRegex(entry["id"], r"^[A-Za-z0-9:_-]+$")
            command = " ".join(entry["command"])
            self.assertIn("fastcopy.py", command)
        self.assertTrue(os.path.exists(os.path.join(HERE, "fastcopy.py")))
        self.assertIn("ui", [p["id"] for p in manifest["panes"]])


if __name__ == "__main__":
    unittest.main()
