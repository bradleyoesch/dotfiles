"""Tests for the open-in plugin. Run: python3 -m unittest -v test_open_in (from this directory)."""

import io
import json
import os
import re
import shlex
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    tomllib = None

import hint
import open_in

HERE = os.path.dirname(os.path.abspath(__file__))


def make_tree(root, files):
    for f in files:
        path = os.path.join(root, f)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write("x\n")


class Tmp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.realpath(self._tmp.name)


class ParseTest(Tmp):
    def test_plain_and_positions(self):
        cases = {
            "a/b.rs": ("a/b.rs", None, None),
            "a/b.rs:12": ("a/b.rs", "12", None),
            "a/b.rs:12:3": ("a/b.rs", "12", "3"),
        }
        for target, (rel, line, col) in cases.items():
            self.assertEqual(open_in.parse(target, self.root), (os.path.join(self.root, rel), line, col))

    def test_absolute_and_home(self):
        self.assertEqual(open_in.parse("/x/y.rs:1", "/cwd")[0], "/x/y.rs")
        self.assertEqual(open_in.parse("~/y.rs", "/cwd")[0], os.path.expanduser("~/y.rs"))

    def test_strips_surrounding_punctuation(self):
        self.assertEqual(open_in.parse("`a.rs:2`,", self.root)[0], os.path.join(self.root, "a.rs"))
        self.assertEqual(open_in.parse("(a.rs)", self.root)[0], os.path.join(self.root, "a.rs"))

    def test_file_url_with_fragment(self):
        self.assertEqual(open_in.parse("file:///x/a%20b.rs#L7", "/")[0:2], ("/x/a b.rs", "7"))
        self.assertEqual(open_in.parse("file:///x/a.rs#L7C4", "/"), ("/x/a.rs", "7", "4"))

    def test_zed_url(self):
        self.assertEqual(open_in.parse("zed://file/x/a.rs:9:2", "/"), ("/x/a.rs", "9", "2"))

    def test_other_zed_url_is_rejected(self):
        with self.assertRaises(ValueError):
            open_in.parse("zed://agent?prompt=hi", "/")

    def test_balanced_parentheses_are_kept(self):
        self.assertEqual(open_in.parse("logs(1)", self.root)[0], os.path.join(self.root, "logs(1)"))
        self.assertEqual(open_in.parse("(see logs(1))", self.root)[0], os.path.join(self.root, "see logs(1)"))
        self.assertEqual(open_in.parse("a.rs:3)", self.root), (os.path.join(self.root, "a.rs"), "3", None))

    def test_file_url_with_encoded_parentheses_and_unicode(self):
        self.assertEqual(open_in.parse("file:///x/a%281%29.rs", "/")[0], "/x/a(1).rs")
        self.assertEqual(open_in.parse("file:///x/caf%C3%A9.md#L2", "/")[0:2], ("/x/caf\u00e9.md", "2"))

    def test_relative_paths_never_look_like_options(self):
        # Every path handed to the editor is absolute, so it cannot be read as a flag.
        self.assertTrue(open_in.parse("-rf", self.root)[0].startswith("/"))
        self.assertTrue(open_in.parse("--help:3", self.root)[0].startswith("/"))


class ResolveTest(Tmp):
    def test_existing_missing_and_directory(self):
        make_tree(self.root, ["src/a.rs"])
        self.assertEqual(open_in.resolve("src/a.rs:4", self.root), (os.path.join(self.root, "src/a.rs"), "4", None))
        self.assertIsNone(open_in.resolve("src/nope.rs", self.root))
        self.assertEqual(open_in.resolve("src", self.root)[0], os.path.join(self.root, "src"))

    def test_falls_back_to_the_git_root(self):
        make_tree(self.root, ["crate/src/a.rs"])
        subprocess.run(["git", "init", "-q", self.root], check=True)
        sub = os.path.join(self.root, "crate/src")
        # Cited from the repo root, while the pane sits in a subfolder.
        found = open_in.resolve("crate/src/a.rs:1", sub)
        self.assertEqual(found[0], os.path.join(self.root, "crate/src/a.rs"))

    def test_no_git_root_fallback_for_absolute_paths(self):
        self.assertIsNone(open_in.resolve("/definitely/not/here.rs", self.root))

    def test_an_empty_target_is_not_the_working_directory(self):
        # An unset HERDR_PLUGIN_CLICKED_URL used to open the cwd as a folder.
        for target in ("", "  ", "``", "()"):
            self.assertIsNone(open_in.resolve(target, self.root), repr(target))

    def test_a_nul_byte_is_just_a_missing_file(self):
        self.assertIsNone(open_in.resolve("file:///etc/hosts%00.rs", self.root))


class GitRootTest(Tmp):
    def setUp(self):
        super().setUp()
        open_in.git_root.cache_clear()
        self.addCleanup(open_in.git_root.cache_clear)

    def test_missing_git_is_no_root(self):
        with mock.patch.object(open_in.subprocess, "run", side_effect=FileNotFoundError("git")):
            self.assertIsNone(open_in.git_root(self.root))

    def test_a_hung_git_is_no_root(self):
        err = subprocess.TimeoutExpired(["git"], 1)
        with mock.patch.object(open_in.subprocess, "run", side_effect=err):
            self.assertIsNone(open_in.git_root(self.root))

    def test_git_runs_once_per_folder(self):
        # find_paths resolves every token on screen; each miss used to start git.
        make_tree(self.root, ["a.rs"])
        real = subprocess.run
        with mock.patch.object(open_in.subprocess, "run", side_effect=real) as run:
            hint.find_paths(" ".join(f"v1.{i}.0 x/{i}.rs" for i in range(30)), self.root)
        self.assertLessEqual(run.call_count, 1)


class OpenInEditorTest(Tmp):
    def run_dry(self, path, line=None, col=None):
        log = os.path.join(self.root, "log")
        with mock.patch.dict(os.environ, {"OPEN_IN_DRYRUN": log}):
            open_in.open_in_editor(path, line, col)
        with open(log) as f:
            return f.read().split()

    def test_opens_inside_the_git_root_project(self):
        make_tree(self.root, ["a.rs"])
        subprocess.run(["git", "init", "-q", self.root], check=True)
        path = os.path.join(self.root, "a.rs")
        self.assertEqual(self.run_dry(path, "3", "5"), ["zed", self.root, f"{path}:3:5"])

    def test_defaults_the_column_to_one(self):
        make_tree(self.root, ["a.rs"])
        path = os.path.join(self.root, "a.rs")
        self.assertEqual(self.run_dry(path, "3")[-1], f"{path}:3:1")

    def test_outside_a_repo_passes_only_the_file(self):
        make_tree(self.root, ["a.rs"])
        with mock.patch.object(open_in, "git_root", return_value=None):
            path = os.path.join(self.root, "a.rs")
            self.assertEqual(self.run_dry(path), ["zed", path])

    def test_a_missing_editor_is_a_clear_error(self):
        make_tree(self.root, ["a.rs"])
        with self.assertRaises(OSError) as cm:
            open_in.open_in_editor(os.path.join(self.root, "a.rs"), template=["definitely-not-an-editor-xyz", "{file}"])
        self.assertIn("not on PATH", str(cm.exception))

    def test_dry_run_quotes_paths_with_spaces(self):
        make_tree(self.root, ["my dir/a b.rs"])
        path = os.path.join(self.root, "my dir/a b.rs")
        log = os.path.join(self.root, "log")
        with mock.patch.dict(os.environ, {"OPEN_IN_DRYRUN": log}), mock.patch.object(open_in, "git_root", return_value=None):
            open_in.open_in_editor(path, "2")
        with open(log) as f:
            self.assertEqual(shlex.split(f.read()), ["zed", f"{path}:2:1"])

    def test_a_failing_editor_is_a_clear_error(self):
        make_tree(self.root, ["a.rs"])
        with self.assertRaises(OSError) as cm:
            open_in.open_in_editor(os.path.join(self.root, "a.rs"), template=["sh", "-c", "echo boom >&2; exit 3"])
        self.assertIn("boom", str(cm.exception))
        self.assertIn("3", str(cm.exception))

    def test_a_hung_editor_times_out(self):
        make_tree(self.root, ["a.rs"])
        with mock.patch.object(open_in, "EDITOR_TIMEOUT", 0.2), self.assertRaises(OSError) as cm:
            open_in.open_in_editor(os.path.join(self.root, "a.rs"), template=["sleep", "5"])
        self.assertIn("did not finish", str(cm.exception))

    def test_an_app_left_running_does_not_hold_the_editor_open(self):
        # Like an editor CLI that starts the app, which inherits its output.
        make_tree(self.root, ["a.rs"])
        with mock.patch.object(open_in, "EDITOR_TIMEOUT", 1):
            open_in.open_in_editor(os.path.join(self.root, "a.rs"), template=["sh", "-c", "sleep 2 & exit 0"])

    def test_link_handler_script(self):
        make_tree(self.root, ["a.rs"])
        log = os.path.join(self.root, "log")
        env = dict(os.environ, OPEN_IN_DRYRUN=log, HERDR_PLUGIN_CLICKED_URL=f"file://{self.root}/a.rs#L2")
        subprocess.run(["sh", os.path.join(HERE, "handle-link.sh")], env=env, check=True)
        with open(log) as f:
            self.assertTrue(f.read().strip().endswith(f"{self.root}/a.rs:2:1"))

    def test_link_handler_without_a_url_opens_nothing(self):
        log = os.path.join(self.root, "log")
        env = dict(os.environ, OPEN_IN_DRYRUN=log)
        env.pop("HERDR_PLUGIN_CLICKED_URL", None)
        env.pop("HERDR_PLUGIN_ID", None)
        r = subprocess.run(["sh", os.path.join(HERE, "handle-link.sh")], env=env, cwd=self.root, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(log))


class MainTest(Tmp):
    def main(self, *args, env=None):
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["open-in", *args]), mock.patch.dict(os.environ, env or {}), \
                mock.patch.object(open_in, "notify") as notify, mock.patch("sys.stderr", err):
            try:
                open_in.main()
                code = 0
            except SystemExit as e:
                code = e.code
        return code, notify

    def test_errors_exit_without_a_traceback(self):
        for target in ("zed://agent?prompt=hi", os.path.join(self.root, "missing.rs")):
            code, _ = self.main(target, env={"HERDR_PLUGIN_CONFIG_DIR": self.root})
            self.assertIsInstance(code, str, target)
            self.assertIn("open-in", code)

    @unittest.skipIf(tomllib is None, "needs Python 3.11+ for tomllib")
    def test_a_failing_editor_exits_cleanly(self):
        make_tree(self.root, ["a.rs"])
        with open(os.path.join(self.root, "config.toml"), "w") as f:
            f.write('editor_command = ["false", "{file}"]')
        code, _ = self.main(os.path.join(self.root, "a.rs"), env={"HERDR_PLUGIN_CONFIG_DIR": self.root})
        self.assertIn("false", code)

    def test_errors_notify_when_run_by_herdr(self):
        _, notify = self.main("zed://agent", env={"HERDR_PLUGIN_CONFIG_DIR": self.root, "HERDR_PLUGIN_ID": "open-in"})
        notify.assert_called_once()
        self.assertIn("zed://", notify.call_args[0][0])


class BuildCommandTest(unittest.TestCase):
    def test_zed_gets_the_project_root_and_a_location(self):
        cmd = open_in.build_command(open_in.EDITORS["zed"], "/r/a.rs", "3", "5", "/r")
        self.assertEqual(cmd, ["zed", "/r", "/r/a.rs:3:5"])

    def test_the_root_argument_is_dropped_outside_a_repo(self):
        cmd = open_in.build_command(open_in.EDITORS["zed"], "/r/a.rs", None, None, None)
        self.assertEqual(cmd, ["zed", "/r/a.rs"])

    def test_sublime_and_vscode_forms(self):
        self.assertEqual(open_in.build_command(open_in.EDITORS["sublime"], "/r/a.rs", "3", None, "/r"), ["subl", "/r/a.rs:3:1"])
        self.assertEqual(
            open_in.build_command(open_in.EDITORS["vscode"], "/r/a.rs", "3", "2", "/r"),
            ["code", "/r", "--goto", "/r/a.rs:3:2"],
        )

    def test_custom_template_placeholders(self):
        cmd = open_in.build_command(["ed", "+{line}", "{file}", "{col}"], "/r/a.rs", None, None, "/r")
        self.assertEqual(cmd, ["ed", "+1", "/r/a.rs", "1"])

    def test_every_preset_formats(self):
        for name, template in open_in.EDITORS.items():
            self.assertTrue(open_in.build_command(template, "/r/a.rs", "1", "1", "/r"), name)


class FindPathsTest(Tmp):
    def setUp(self):
        super().setUp()
        make_tree(self.root, ["src/lib.rs", "Cargo.toml", ".hidden/x.md"])

    def found(self, text):
        return [text[s:e] for _, s, e in hint.find_paths(text, self.root)]

    def test_existing_paths_with_and_without_positions(self):
        self.assertEqual(
            self.found("see src/lib.rs:12:3 and Cargo.toml, .hidden/x.md"),
            ["src/lib.rs:12:3", "Cargo.toml", ".hidden/x.md"],
        )

    def test_skips_things_that_are_not_files(self):
        for text in ("nope/x.rs", "v1.2.3", "https://example.com/a/b.md", "the quick fox", "3/5", "WorkerAssigned::into_entry"):
            self.assertEqual(self.found(text), [], text)

    def test_trailing_period_is_not_part_of_the_path(self):
        self.assertEqual(self.found("It is in src/lib.rs."), ["src/lib.rs"])

    def test_non_ascii_names_match(self):
        make_tree(self.root, ["docs/caf\u00e9.md", "\u6587\u6863/\u8bf4\u660e.md"])
        self.assertEqual(
            self.found("see docs/caf\u00e9.md and \u6587\u6863/\u8bf4\u660e.md:3"),
            ["docs/caf\u00e9.md", "\u6587\u6863/\u8bf4\u660e.md:3"],
        )

    def test_directories_match(self):
        self.assertEqual(self.found("open src now"), [])  # a bare word has no / or .
        self.assertEqual(self.found("open ./src now"), ["./src"])


class ColorTest(unittest.TestCase):
    def test_names_and_aliases(self):
        self.assertEqual(hint.parse_color("green"), "32")
        self.assertEqual(hint.parse_color("bright-green"), "92")
        self.assertEqual(hint.parse_color("Light Green"), "92")
        self.assertEqual(hint.parse_color("light_magenta"), "95")

    def test_numbers_and_hex(self):
        self.assertEqual(hint.parse_color("214"), "38;5;214")
        self.assertEqual(hint.parse_color("#aa0033"), "38;2;170;0;51")

    def test_none(self):
        for v in ("none", "", "default"):
            self.assertEqual(hint.parse_color(v), hint.STYLE_NORMAL)

    def test_unknown_color_is_an_error(self):
        for v in ("chartreuse", "#abc", "300"):
            with self.assertRaises(ValueError):
                hint.parse_color(v)


class AnsiTest(unittest.TestCase):
    def cells(self, line):
        return hint.parse_ansi([line])[0]

    def text(self, line):
        return "".join(c for c, _ in self.cells(line))

    def test_plain_text_has_the_normal_style(self):
        self.assertEqual(self.cells("ab"), [("a", "0"), ("b", "0")])

    def test_colors_stack_and_reset(self):
        cells = self.cells("\x1b[1m\x1b[31mA\x1b[0mB")
        self.assertEqual(cells, [("A", "1;31"), ("B", "0")])

    def test_style_carries_to_the_next_row(self):
        rows = hint.parse_ansi(["\x1b[32mA", "B"])
        self.assertEqual(rows[1], [("B", "32")])

    def test_drops_carriage_return_and_other_sequences(self):
        self.assertEqual(self.text("a\x1b[2Kb\x1b]8;;http://x\x1b\\c\x1b]8;;\x07d\r"), "abcd")

    def test_keeps_true_color_params(self):
        self.assertEqual(self.cells("\x1b[38;2;1;2;3mA")[0], ("A", "38;2;1;2;3"))


class ConfigTest(Tmp):
    def write(self, toml):
        with open(os.path.join(self.root, "config.toml"), "w") as f:
            f.write(toml)

    def load(self, toml=None):
        env = {"HERDR_PLUGIN_CONFIG_DIR": self.root}
        if toml is not None:
            if tomllib is None:
                self.skipTest("needs Python 3.11+ for tomllib")
            self.write(toml)
        with mock.patch.dict(os.environ, env):
            return hint.load_config()

    def test_default_editor_is_zed(self):
        self.assertEqual(self.load()["editor"], ["zed", "{root}", "{location}"])

    def test_editor_presets_and_aliases(self):
        self.assertEqual(self.load('editor = "sublime"')["editor"][0], "subl")
        self.assertEqual(self.load('editor = "subl"')["editor"][0], "subl")
        self.assertEqual(self.load('editor = "code"')["editor"][0], "code")
        self.assertEqual(self.load('editor = "cursor"')["editor"][0], "cursor")

    def test_editor_command_overrides_the_preset(self):
        cfg = self.load('editor = "zed"\neditor_command = ["mine", "+{line}", "{file}"]')
        self.assertEqual(cfg["editor"], ["mine", "+{line}", "{file}"])

    def test_defaults_are_mouse_and_underline(self):
        cfg = self.load()
        self.assertEqual((cfg["keys"], cfg["mouse"]), (False, True))
        self.assertEqual((cfg["mark_color"], cfg["mark_decoration"]), (None, "4"))

    def test_without_a_config_dir(self):
        with mock.patch.dict(os.environ, {"HOME": self.root}):
            os.environ.pop("HERDR_PLUGIN_CONFIG_DIR", None)
            self.assertTrue(hint.load_config()["mouse"])

    def test_bad_toml_names_the_file(self):
        with self.assertRaises(ValueError) as cm:
            self.load("editor = ")
        self.assertIn("config.toml", str(cm.exception))

    def test_a_non_table_value_type_is_rejected(self):
        with self.assertRaises(ValueError):
            self.load('alphabet = 3')
        with self.assertRaises(ValueError):
            self.load('alphabet = "a"')

    @unittest.skipIf(tomllib is None, "needs Python 3.11+ for tomllib")
    def test_a_broken_herdr_config_draws_with_the_defaults(self):
        path = os.path.join(self.root, "herdr.toml")
        with open(path, "w") as f:
            f.write("[ui\n")
        with mock.patch.dict(os.environ, {"HERDR_CONFIG_PATH": path}):
            self.assertEqual(hint.herdr_ui_config()["borders"], "auto")

    def test_without_tomllib_the_file_is_ignored_with_a_warning(self):
        err = io.StringIO()
        self.write('editor = "sublime"')
        with mock.patch.object(open_in, "tomllib", None), mock.patch("sys.stderr", err):
            cfg = self.load()
        self.assertEqual(cfg["editor"][0], "zed")
        self.assertIn("3.11", err.getvalue())

    def test_keys_decide_whether_there_are_letters(self):
        self.assertTrue(self.load('input = ["keys", "mouse"]')["keys"])
        self.assertTrue(self.load('input = "keys"')["keys"])
        self.assertFalse(self.load('input = ["keys"]')["mouse"])

    def test_color_and_decoration_are_independent(self):
        cfg = self.load('mark_color = "#aa0033"\nmark_decoration = "invert"')
        self.assertEqual((cfg["mark_color"], cfg["mark_decoration"]), ("38;2;170;0;51", "7"))
        cfg = self.load('mark_decoration = "none"')
        self.assertEqual((cfg["mark_color"], cfg["mark_decoration"]), (None, ""))

    def test_invalid_settings_are_rejected(self):
        for toml in (
            'input = []',
            'input = ["pen"]',
            'mark_decoration = "bold"',
            'mark_color = "chartreuse"',
            'mode = "click"',
            'pane_colors = "plain"',
            'editor = "emacs"',
            'editor_command = []',
            'editor_command = "subl"',
            'editor_command = ["e", "+{line}:{column}", "{file}"]',
            'editor_command = ["e", "{", "{file}"]',
            'editor_command = ["e", "{0}"]',
        ):
            with self.assertRaises(ValueError, msg=toml):
                self.load(toml)


def snapshot(cwd, lines, others=None):
    return {
        "target": "p1",
        "cwd": cwd,
        "layout": {"area": {"x": 0, "y": 0, "width": 40, "height": 6},
                   "panes": [{"pane_id": "p1", "rect": {"x": 0, "y": 0, "width": 40, "height": 6}}]},
        "ui": {"borders": "auto", "outer_borders": False, "gaps": True, "scrollbars": False, "accent": None},
        "lines": lines,
        "others": others or {},
    }


class ViewTest(Tmp):
    def setUp(self):
        super().setUp()
        make_tree(self.root, ["a.rs"])
        self.snap = snapshot(self.root, ["hi \x1b[32ma.rs:3\x1b[0m there", "", ""])

    def view(self, **overrides):
        with mock.patch.dict(os.environ, {"HERDR_PLUGIN_CONFIG_DIR": self.root}):
            cfg = hint.load_config()
        cfg.update(overrides)
        return hint.View(self.snap, cfg, 40, 6)

    def test_default_underlines_the_path_and_keeps_its_color(self):
        frame = self.view().frame()
        self.assertIn("\x1b[0;32;4ma.rs:3", frame)
        self.assertIn("hi ", frame)

    def test_color_and_invert_are_applied(self):
        v = self.view(mark_color=hint.parse_color("#aa0033"), mark_decoration="7")
        self.assertIn("38;2;170;0;51;7", v.frame())

    def test_labels_replace_the_first_characters_only_with_keys(self):
        self.assertIn("a.rs:3", self.view().frame())
        frame = self.view(keys=True).frame()
        self.assertNotIn("a.rs:3", frame)  # the label letter replaces the "a"
        self.assertIn(".rs:3", frame)

    def test_click_and_hover_find_the_path(self):
        v = self.view()
        v.frame()
        self.assertEqual(v.click(4, 0), ("a.rs:3", ["path"], False))
        self.assertIsNone(v.click(0, 0))
        self.assertTrue(v.set_hover(4, 0))
        self.assertFalse(v.set_hover(5, 0))  # still the same path
        self.assertTrue(v.set_hover(0, 0))

    def test_a_missing_file_is_not_marked(self):
        self.snap["lines"] = ["see nope.rs:3"]
        v = self.view()
        v.frame()
        self.assertIsNone(v.click(5, 0))

    def test_other_panes_are_grey_and_the_target_border_uses_the_accent(self):
        snap = self.snap
        snap["layout"]["panes"] = [
            {"pane_id": "p1", "rect": {"x": 0, "y": 0, "width": 20, "height": 6}},
            {"pane_id": "p2", "rect": {"x": 20, "y": 0, "width": 20, "height": 6}},
        ]
        snap["ui"]["accent"] = "#64aae3"
        snap["others"] = {"p2": ["other pane"]}
        frame = self.view().frame()
        self.assertIn("38;5;240", frame)  # backdrop grey
        self.assertIn("38;2;100;170;227", frame)  # accent border


class ScreenTest(unittest.TestCase):
    def test_control_characters_cannot_move_the_cursor(self):
        screen = hint.Screen(6, 1)
        screen.text(0, 0, ["a\tb\x07\x08c"], hint.STYLE_NORMAL)
        frame = screen.render()
        for ch in "\t\x07\x08":
            self.assertNotIn(ch, frame)

    def test_a_narrow_char_over_half_a_wide_one_keeps_the_row_width(self):
        for x in (0, 1):
            screen = hint.Screen(4, 1)
            screen.text(0, 0, ["\u6587ab"], hint.STYLE_NORMAL)
            screen.put(x, 0, "x", hint.STYLE_NORMAL)
            row = [c for c in screen.cells[0] if c is not None]
            self.assertEqual(sum(hint.char_width(c[0]) for c in row), 4, x)


class KeysTest(unittest.TestCase):
    def keys(self, data):
        r, w = os.pipe()
        os.write(w, data)
        os.close(w)
        term = hint.Terminal()
        term.fd = r
        out = []
        try:
            out = list(term.keys())
        finally:
            os.close(r)
        return out

    def test_left_press_is_a_click_with_zero_based_cells(self):
        self.assertEqual(self.keys(b"\x1b[<0;10;3M")[:1], [("click", 9, 2)])

    def test_release_wheel_and_other_buttons_are_ignored(self):
        self.assertEqual(self.keys(b"\x1b[<0;10;3m\x1b[<64;10;3M\x1b[<2;10;3M"), [])

    def test_modifier_bits_do_not_stop_a_click(self):
        self.assertEqual(self.keys(b"\x1b[<16;1;1M")[:1], [("click", 0, 0)])  # ctrl
        self.assertEqual(self.keys(b"\x1b[<8;1;1M")[:1], [("click", 0, 0)])  # alt

    def test_motion_is_a_move(self):
        self.assertEqual(self.keys(b"\x1b[<35;5;2M")[:1], [("move", 4, 1)])

    def test_letters_and_named_keys(self):
        self.assertEqual(self.keys(b"as\r\x7f")[:4], ["a", "s", "enter", "backspace"])

    def test_a_signal_wakeup_is_a_resize(self):
        r, w = os.pipe()
        wr, ww = os.pipe()
        self.addCleanup(os.close, r)
        self.addCleanup(os.close, wr)
        self.addCleanup(os.close, ww)
        os.write(ww, b"\x1c")  # what signal.set_wakeup_fd writes for SIGWINCH
        os.write(w, b"a")
        os.close(w)
        term = hint.Terminal()
        term.fd, term.wake_fd = r, wr
        self.assertEqual(list(term.keys())[:2], ["resize", "a"])

    def test_waiting_for_a_key_ignores_pointer_motion(self):
        r, w = os.pipe()
        self.addCleanup(os.close, r)
        os.write(w, b"\x1b[<35;5;2M\x1b[<35;6;2M\x1b[<0;6;2mq")
        os.close(w)
        term = hint.Terminal()
        term.fd = r
        self.assertEqual(term.wait_for_key(), "q")
        self.assertIsNone(term.wait_for_key())  # input closed


class FakeHerdr:
    """A herdr socket that answers each request with the given reply bytes."""

    def __init__(self, test, reply):
        d = tempfile.mkdtemp(dir="/tmp")
        test.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        self.path = os.path.join(d, "s")
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(self.path)
        self.server.listen(1)
        test.addCleanup(self.server.close)
        self.requests = []

        def serve():
            conn, _ = self.server.accept()
            with conn:
                self.requests.append(json.loads(conn.makefile().readline()))
                if reply is not None:
                    conn.sendall(reply)

        threading.Thread(target=serve, daemon=True).start()


class HerdrTest(unittest.TestCase):
    def call(self, reply, **env):
        fake = FakeHerdr(self, reply)
        with mock.patch.dict(os.environ, dict(HERDR_SOCKET_PATH=fake.path, **env)):
            return hint.herdr("pane.get", pane_id="p1"), fake

    def test_result(self):
        result, fake = self.call(b'{"id":"x","result":{"pane":{}}}\n')
        self.assertEqual(result, {"pane": {}})
        self.assertEqual(fake.requests[0]["params"], {"pane_id": "p1"})

    def test_error_response(self):
        with self.assertRaises(hint.HerdrError) as cm:
            self.call(b'{"id":"x","error":{"code":"nope","message":"no pane"}}\n')
        self.assertIn("no pane", str(cm.exception))

    def test_closed_without_a_reply(self):
        with self.assertRaises(hint.HerdrError):
            self.call(b"")

    def test_no_socket(self):
        with mock.patch.dict(os.environ, {}), self.assertRaises(hint.HerdrError):
            os.environ.pop("HERDR_SOCKET_PATH", None)
            hint.herdr("ping")

    def test_a_silent_server_times_out(self):
        fake = FakeHerdr(self, None)
        with mock.patch.dict(os.environ, HERDR_SOCKET_PATH=fake.path), \
                mock.patch.object(open_in, "HERDR_TIMEOUT", 0.2), self.assertRaises(hint.HerdrError):
            hint.herdr("ping")

    def test_notify_never_raises(self):
        with mock.patch.dict(os.environ, {}):
            os.environ.pop("HERDR_SOCKET_PATH", None)
            open_in.notify("open-in: something broke")


class SnapshotTest(Tmp):
    def save(self, view=None):
        make_tree(self.root, ["a.rs"])
        snap = snapshot(self.root, ["hi a.rs"])
        env = {"HERDR_PLUGIN_STATE_DIR": self.root, "HERDR_PLUGIN_CONFIG_DIR": self.root}
        with mock.patch.dict(os.environ, env), mock.patch.object(hint, "take_snapshot", return_value=snap):
            if view:
                with mock.patch.object(hint, "View", side_effect=view):
                    return hint.save_snapshot("p1")
            return hint.save_snapshot("p1")

    def test_snapshot_files_are_private_and_unique(self):
        a, b = self.save(), self.save()
        self.assertNotEqual(a, b)
        for p in (a, a + ".frame"):
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600, p)

    def test_a_render_failure_leaves_no_files(self):
        with self.assertRaises(RuntimeError):
            self.save(view=RuntimeError("boom"))
        self.assertEqual([f for f in os.listdir(self.root) if f.startswith("snapshot")], [])

    def test_a_write_failure_leaves_no_files(self):
        with mock.patch.object(hint.os, "fdopen", side_effect=[mock.DEFAULT, OSError("disk full")], wraps=os.fdopen):
            with self.assertRaises(OSError):
                self.save()
        self.assertEqual([f for f in os.listdir(self.root) if f.startswith("snapshot")], [])

    def test_stale_snapshots_are_swept(self):
        old = os.path.join(self.root, "snapshot-old.json")
        for p in (old, old + ".frame"):
            open(p, "w").close()
            os.utime(p, (0, 0))
        self.save()
        self.assertFalse(os.path.exists(old))
        self.assertFalse(os.path.exists(old + ".frame"))

    def test_the_ui_removes_an_unreadable_snapshot(self):
        path = os.path.join(self.root, "snapshot-x.json")
        for p, body in ((path, "{not json"), (path + ".frame", "")):
            with open(p, "w") as f:
                f.write(body)
        with mock.patch.dict(os.environ, OPEN_IN_SNAPSHOT=path), self.assertRaises(ValueError):
            hint.cmd_ui()
        self.assertFalse(os.path.exists(path))
        self.assertFalse(os.path.exists(path + ".frame"))

    def test_no_paths_means_no_snapshot_and_no_overlay(self):
        snap = snapshot(self.root, ["nothing to open here"])
        env = {"HERDR_PLUGIN_STATE_DIR": self.root, "HERDR_PLUGIN_CONFIG_DIR": self.root, "HERDR_PANE_ID": "p1"}
        with mock.patch.dict(os.environ, env), mock.patch.object(hint, "take_snapshot", return_value=snap), \
                mock.patch.object(hint, "herdr") as herdr, mock.patch.object(open_in, "notify") as notify:
            hint.cmd_open()
        herdr.assert_not_called()
        notify.assert_called_once()
        self.assertEqual([f for f in os.listdir(self.root) if f.startswith("snapshot")], [])

    def test_take_snapshot_survives_a_missing_cwd(self):
        layout = snapshot(self.root, [])["layout"]

        def fake(method, **params):
            if method == "pane.layout":
                return {"layout": layout}
            if method == "pane.read":
                return {"read": {"text": "hi"}}
            raise hint.HerdrError("pane.get: gone")

        with mock.patch.object(hint, "herdr", side_effect=fake), \
                mock.patch.object(hint, "herdr_ui_config", return_value=snapshot("", [])["ui"]):
            snap = hint.take_snapshot("p1")
        self.assertIsNone(snap["cwd"])
        self.assertEqual(snap["lines"], ["hi"])


class HintMainTest(unittest.TestCase):
    def run_main(self, cmd, error):
        err = io.StringIO()
        target = "cmd_open" if cmd == "open" else "cmd_ui"
        with mock.patch.object(sys, "argv", ["hint.py", cmd]), mock.patch.object(hint, target, side_effect=error), \
                mock.patch.object(open_in, "notify") as notify, mock.patch("sys.stderr", err), \
                self.assertRaises(SystemExit) as cm:
            hint.main()
        return cm.exception.code, notify, err.getvalue()

    def test_errors_are_one_line_and_notified(self):
        for cmd in ("open", "ui"):
            code, notify, err = self.run_main(cmd, hint.HerdrError("pane.layout: no pane"))
            self.assertEqual(code, 1)
            self.assertIn("open-in: pane.layout: no pane", err)
            self.assertNotIn("Traceback", err)
            notify.assert_called_once()

    def test_unexpected_errors_keep_the_traceback_in_the_log(self):
        code, notify, err = self.run_main("open", KeyError("boom"))
        self.assertEqual(code, 1)
        self.assertIn("Traceback", err)
        notify.assert_called_once()


@unittest.skipIf(tomllib is None, "needs Python 3.11+ for tomllib")
class ManifestTest(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(HERE, "herdr-plugin.toml"), "rb") as f:
            self.m = tomllib.load(f)

    def test_required_fields(self):
        for key in ("id", "name", "version", "min_herdr_version", "description", "platforms"):
            self.assertIn(key, self.m)

    def test_ids_use_only_allowed_characters(self):
        for group in ("actions", "panes", "link_handlers"):
            for item in self.m[group]:
                self.assertRegex(item["id"], r"^[A-Za-z0-9:_-]+$")

    def test_link_handlers_point_at_declared_actions(self):
        actions = {a["id"] for a in self.m["actions"]}
        for h in self.m["link_handlers"]:
            self.assertIn(h["action"], actions)

    def test_link_pattern_matches_file_and_zed_urls_only(self):
        pattern = re.compile(self.m["link_handlers"][0]["pattern"])
        self.assertTrue(pattern.search("file:///a/b.rs"))
        self.assertTrue(pattern.search("zed://file/a/b.rs:3"))
        self.assertFalse(pattern.search("https://example.com/a.rs"))

    def test_hint_action_and_ui_pane_exist(self):
        self.assertIn("hint", {a["id"] for a in self.m["actions"]})
        self.assertIn("ui", {p["id"] for p in self.m["panes"]})

    def test_commands_run_files_that_exist(self):
        for a in self.m["actions"]:
            script = next(p for p in a["command"] if p.endswith((".py", ".sh")))
            self.assertTrue(os.path.exists(os.path.join(HERE, script)), script)


if __name__ == "__main__":
    unittest.main()
