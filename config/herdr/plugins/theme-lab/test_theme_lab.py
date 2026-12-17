import unittest

from theme_lab import parse_osc_color, theme_block, theme_text, validate, with_theme

CONFIG = """onboarding = false

[ui]
tab_bar_position = "bottom"

[theme]
name = "one-dark"

[theme.custom]
accent = "#64aae3"

# Comment about sound
[ui.sound]
enabled = false
"""


class WithThemeTest(unittest.TestCase):
    def test_replaces_theme_tables_in_place(self):
        out = with_theme(CONFIG, theme_block("dracula", {"red": "#ff0000"}))
        self.assertEqual(out, """onboarding = false

[ui]
tab_bar_position = "bottom"

[theme]
name = "dracula"
auto_switch = false

[theme.custom]
red = "#ff0000"

# Comment about sound
[ui.sound]
enabled = false
""")

    def test_putting_back_the_original_leaves_config_unchanged(self):
        self.assertEqual(with_theme(CONFIG, theme_text(CONFIG)), CONFIG)

    def test_comment_above_next_table_is_not_part_of_theme(self):
        self.assertNotIn("Comment about sound", theme_text(CONFIG))

    def test_appends_when_config_has_no_theme(self):
        out = with_theme('[ui]\nx = 1\n', theme_block("nord", {}))
        self.assertEqual(out, '[ui]\nx = 1\n\n[theme]\nname = "nord"\nauto_switch = false\n')

    def test_empty_block_removes_theme(self):
        out = with_theme(CONFIG, "")
        self.assertNotIn("[theme", out)
        self.assertIn("# Comment about sound\n[ui.sound]", out)
        tomllib_parse(out)


class ValidateTest(unittest.TestCase):
    def test_accepts_hex_and_reset(self):
        self.assertEqual(
            validate({"name": "one-dark", "custom": {"accent": "#64AAE3", "sidebar_bg": "reset"}}),
            ("one-dark", {"accent": "#64AAE3", "sidebar_bg": "reset"}),
        )

    def test_rejects_unknown_color_name(self):
        with self.assertRaises(ValueError):
            validate({"name": "one-dark", "custom": {"accnet": "#000000"}})

    def test_rejects_bad_value(self):
        with self.assertRaises(ValueError):
            validate({"name": "one-dark", "custom": {"accent": '#000"\n[keys]'}})

    def test_rejects_bad_theme_name(self):
        with self.assertRaises(ValueError):
            validate({"name": 'x"\n[keys]', "custom": {}})


class OscTest(unittest.TestCase):
    def test_parses_16_bit_reply(self):
        self.assertEqual(parse_osc_color("\033]11;rgb:1717/1717/1717\033\\", 11), "#171717")

    def test_parses_8_bit_reply(self):
        self.assertEqual(parse_osc_color("\033]10;rgb:fa/fa/fa\007", 10), "#fafafa")

    def test_missing_reply(self):
        self.assertIsNone(parse_osc_color("", 11))


def tomllib_parse(text):
    import tomllib
    return tomllib.loads(text)


if __name__ == "__main__":
    unittest.main()
