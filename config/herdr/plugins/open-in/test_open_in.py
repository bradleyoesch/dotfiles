"""Tests for the open-in plugin. Run: python3 -m unittest -v test_open_in (from this directory)."""

import os
import re
import subprocess
import tempfile
import tomllib
import unittest
from unittest import mock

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
        with self.assertRaises(SystemExit):
            open_in.parse("zed://agent?prompt=hi", "/")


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

    def test_link_handler_script(self):
        make_tree(self.root, ["a.rs"])
        log = os.path.join(self.root, "log")
        env = dict(os.environ, OPEN_IN_DRYRUN=log, HERDR_PLUGIN_CLICKED_URL=f"file://{self.root}/a.rs#L2")
        subprocess.run(["sh", os.path.join(HERE, "handle-link.sh")], env=env, check=True)
        with open(log) as f:
            self.assertTrue(f.read().strip().endswith(f"{self.root}/a.rs:2:1"))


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
    def load(self, toml=None):
        env = {"HERDR_PLUGIN_CONFIG_DIR": self.root}
        if toml is not None:
            with open(os.path.join(self.root, "config.toml"), "w") as f:
                f.write(toml)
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
        with mock.patch.dict(os.environ, clear=False):
            os.environ.pop("HERDR_PLUGIN_CONFIG_DIR", None)
            self.assertTrue(hint.load_config()["mouse"])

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
