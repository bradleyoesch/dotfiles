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

import os
import re
import tempfile
import unittest

import fastcopy as fc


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


class ConfigTest(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
