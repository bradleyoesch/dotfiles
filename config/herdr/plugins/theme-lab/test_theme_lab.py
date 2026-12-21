import http.client
import json
import os
import shutil
import socket
import stat
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import theme_lab as tl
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
    if tl.tomllib is None:
        return None
    return tl.tomllib.loads(text)


needs_toml = unittest.skipIf(tl.tomllib is None, "needs Python 3.11+ for tomllib")
NAMES = set(json.loads((Path(tl.__file__).parent / "palettes.json").read_text()))

MODES = """[theme]
name = "nord"
auto_switch = true
dark_name = "nord"
light_name = "one-light"

[theme.custom]
accent = "#64aae3"

[theme.custom.dark]
panel_bg = "#000000"

[ui]
x = 1
"""


class SplitThemeTest(unittest.TestCase):
    def test_array_rows_are_not_table_headers(self):
        text = '[theme]\nname = "nord"\n\n[keys]\nlist = [\n  ["theme", "b"],\n]\n'
        self.assertEqual(theme_text(text), '[theme]\nname = "nord"\n')

    def test_header_with_comment_and_quotes(self):
        text = "[ui]\nx = 1\n\n['theme'] # mine\nname = \"nord\"\n"
        self.assertIn("name", theme_text(text))
        self.assertNotIn("[ui]", theme_text(text))

    def test_quoted_table_name_ends_theme(self):
        text = '[theme]\nname = "nord"\n\n["my table!"]\nx = 1\n'
        self.assertEqual(theme_text(text), '[theme]\nname = "nord"\n')

    def test_finds_theme_set_outside_tables(self):
        self.assertTrue(tl.theme_outside_tables('theme.name = "nord"\n[ui]\nx = 1\n'))
        self.assertTrue(tl.theme_outside_tables('theme = { name = "nord" }\n'))
        self.assertFalse(tl.theme_outside_tables('[ui]\ntheme = "x"\n'))
        self.assertFalse(tl.theme_outside_tables(CONFIG))


class ThemeBlockTest(unittest.TestCase):
    def test_keeps_mode_keys_and_subtables_it_does_not_edit(self):
        out = with_theme(MODES, theme_block("dracula", {"red": "#ff0000"}, theme_text(MODES)))
        self.assertEqual(out, """[theme]
name = "dracula"
auto_switch = false
dark_name = "nord"
light_name = "one-light"

[theme.custom]
red = "#ff0000"

[theme.custom.dark]
panel_bg = "#000000"

[ui]
x = 1
""")

    def test_trying_twice_is_stable(self):
        once = with_theme(MODES, theme_block("dracula", {}, theme_text(MODES)))
        twice = with_theme(once, theme_block("dracula", {}, theme_text(once)))
        self.assertEqual(once, twice)


class CurrentThemeTest(unittest.TestCase):
    def test_only_known_color_tokens(self):
        self.assertEqual(tl.current_theme(MODES), {"name": "nord", "custom": {"accent": "#64aae3"}})

    def test_missing_theme_is_herdr_default(self):
        self.assertEqual(tl.current_theme("[ui]\nx = 1\n"), {"name": "catppuccin", "custom": {}})

    def test_malformed_toml_still_reads_the_theme(self):
        text = '[theme]\nname = "nord"\n[theme.custom]\nred = "#ff0000"\n[ui\n'
        self.assertEqual(tl.current_theme(text), {"name": "nord", "custom": {"red": "#ff0000"}})

    @needs_toml
    def test_warns_about_malformed_toml(self):
        self.assertIn("TOML", tl.config_warning("[ui\n"))

    def test_works_without_tomllib(self):
        with mock.patch.object(tl, "tomllib", None):
            self.assertEqual(tl.current_theme(MODES), {"name": "nord", "custom": {"accent": "#64aae3"}})
            self.assertIsNone(tl.config_warning(MODES))

    def test_warns_about_theme_outside_tables(self):
        self.assertIn("[theme] table", tl.config_warning('theme.name = "nord"\n'))


class ValidateMoreTest(unittest.TestCase):
    def test_accepts_other_herdr_color_forms(self):
        custom = {"accent": "rgb(1, 2, 255)", "red": "Red", "text": "DEFAULT"}
        self.assertEqual(validate({"name": "nord", "custom": custom}), ("nord", custom))

    def test_rejects_rgb_out_of_range(self):
        with self.assertRaises(ValueError):
            validate({"name": "nord", "custom": {"accent": "rgb(1, 2, 256)"}})

    def test_rejects_non_string_values(self):
        for payload in ([], {"name": 3}, {"name": "nord", "custom": []},
                        {"name": "nord", "custom": {"accent": 3}}):
            with self.assertRaises(ValueError, msg=payload):
                validate(payload)

    def test_rejects_theme_herdr_does_not_know(self):
        with self.assertRaises(ValueError):
            validate({"name": "not-a-theme", "custom": {}}, NAMES)
        self.assertEqual(validate({"name": "vesper"}, NAMES), ("vesper", {}))


class FakeHerdr:
    """Stands in for the herdr binary: records calls, and fails config check on demand."""

    def __init__(self, check_ok=True, delay=0):
        self.calls, self.check_ok, self.delay = [], check_ok, delay
        self.active = self.most_active = 0
        self.lock = threading.Lock()

    def __call__(self, *args):
        with self.lock:
            self.calls.append(args)
            self.active += 1
            self.most_active = max(self.most_active, self.active)
        time.sleep(self.delay)
        with self.lock:
            self.active -= 1
        if args == ("config", "check"):
            return (0, "config: ok") if self.check_ok else (1, "config: issues found\nbad")
        return 0, ""


class LabTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.path = self.dir / "config.toml"
        self.path.write_text(CONFIG)
        self.fake = FakeHerdr()
        env = mock.patch.dict(os.environ, {"HERDR_PLUGIN_STATE_DIR": str(self.dir / "state")})
        env.start()
        self.addCleanup(env.stop)

    def lab(self):
        return tl.Lab(self.path, run=self.fake)

    def test_try_then_undo_round_trip(self):
        lab = self.lab()
        self.assertTrue(lab.try_theme("dracula", {"red": "#ff0000"})["ok"])
        self.assertIn('name = "dracula"', self.path.read_text())
        self.assertIn(("server", "reload-config"), self.fake.calls)
        self.assertTrue(lab.undo()["ok"])
        self.assertEqual(self.path.read_text(), CONFIG)

    def test_failed_check_puts_file_back(self):
        self.fake.check_ok = False
        result = self.lab().try_theme("dracula", {})
        self.assertFalse(result["ok"])
        self.assertIn("bad", result["message"])
        self.assertEqual(self.path.read_text(), CONFIG)

    def test_missing_herdr_puts_file_back(self):
        lab = tl.Lab(self.path)
        with mock.patch.dict(os.environ, {"HERDR_BIN_PATH": str(self.dir / "no-herdr")}):
            result = lab.try_theme("dracula", {})
        self.assertFalse(result["ok"])
        self.assertIn("no-herdr", result["message"])
        self.assertEqual(self.path.read_text(), CONFIG)

    def test_writes_through_a_symlink(self):
        real = self.dir / "dotfiles.toml"
        self.path.rename(real)
        self.path.symlink_to(real)
        self.lab().try_theme("dracula", {})
        self.assertTrue(self.path.is_symlink())
        self.assertIn('name = "dracula"', real.read_text())

    def test_keeps_file_mode(self):
        os.chmod(self.path, 0o600)
        self.lab().try_theme("dracula", {})
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.endswith(".tmp")], [])

    def test_missing_config_is_created_then_removed_on_undo(self):
        self.path.unlink()
        lab = self.lab()
        self.assertTrue(lab.try_theme("nord", {})["ok"])
        self.assertIn('name = "nord"', self.path.read_text())
        self.assertTrue(lab.undo()["ok"])
        self.assertFalse(self.path.exists())

    def test_refuses_theme_set_outside_tables(self):
        text = 'theme.name = "nord"\n'
        self.path.write_text(text)
        result = self.lab().try_theme("dracula", {})
        self.assertFalse(result["ok"])
        self.assertIn("[theme] table", result["message"])
        self.assertEqual(self.path.read_text(), text)
        self.assertEqual(self.fake.calls, [])

    def test_backs_up_the_config_once(self):
        lab = self.lab()
        lab.try_theme("dracula", {})
        lab.try_theme("nord", {})
        self.assertEqual((self.dir / "state" / "config.toml.bak").read_text(), CONFIG)

    def test_close_undoes_tries(self):
        lab = self.lab()
        lab.try_theme("dracula", {})
        self.assertTrue(lab.close()["ok"])
        self.assertTrue(lab.done.is_set())
        self.assertEqual(self.path.read_text(), CONFIG)

    def test_save_keeps_theme(self):
        lab = self.lab()
        self.assertTrue(lab.save("dracula", {})["ok"])
        lab.finish()
        self.assertIn('name = "dracula"', self.path.read_text())

    def test_finish_undoes_and_refuses_later_writes(self):
        lab = self.lab()
        lab.try_theme("dracula", {})
        lab.finish()
        self.assertEqual(self.path.read_text(), CONFIG)
        self.assertFalse(lab.try_theme("nord", {})["ok"])
        self.assertEqual(self.path.read_text(), CONFIG)

    def test_writes_one_at_a_time(self):
        self.fake.delay = 0.05
        lab = self.lab()
        threads = [threading.Thread(target=lab.try_theme, args=(n, {})) for n in ("nord", "dracula")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(self.fake.most_active, 1)


class HerdrTest(unittest.TestCase):
    def test_missing_binary_is_an_error_not_a_crash(self):
        with mock.patch.dict(os.environ, {"HERDR_BIN_PATH": "/nonexistent/herdr"}):
            code, out = tl.herdr("config", "check")
        self.assertNotEqual(code, 0)
        self.assertIn("/nonexistent/herdr", out)


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.path = self.dir / "config.toml"
        self.path.write_text(CONFIG)
        self.lab = tl.Lab(self.path, run=FakeHerdr())
        self.server, self.url = tl.serve(self.lab, tl.FALLBACK_TERMINAL, "tok", port=0)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]
        self.origin = f"http://127.0.0.1:{self.port}"

    def request(self, method, path, body=None, headers=None, token="tok"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        sent = {"Origin": self.origin} if method == "POST" else {}
        if token:
            sent["X-Theme-Lab-Token"] = token
        sent.update(headers or {})
        data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
        conn.request(method, path, body=data, headers=sent)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        try:
            return resp.status, json.loads(raw), resp
        except ValueError:
            return resp.status, raw, resp

    def test_url_has_token_and_loopback_address(self):
        self.assertEqual(self.url, f"http://127.0.0.1:{self.port}/#token=tok")

    def test_page_needs_no_token(self):
        status, body, resp = self.request("GET", "/", token=None)
        self.assertEqual(status, 200)
        self.assertIn(b"<html", body)
        self.assertIn("frame-ancestors 'none'", resp.getheader("Content-Security-Policy"))

    def test_api_needs_token(self):
        self.assertEqual(self.request("GET", "/api/init", token=None)[0], 403)
        self.assertEqual(self.request("GET", "/api/init", token="nope")[0], 403)
        status, body, _ = self.request("GET", "/api/init")
        self.assertEqual(status, 200)
        self.assertEqual(body["current"]["name"], "one-dark")

    def test_rejects_other_hosts(self):
        status, _, _ = self.request("GET", "/", headers={"Host": f"evil.example:{self.port}"})
        self.assertEqual(status, 403)

    def test_post_needs_own_origin_and_token(self):
        payload = {"name": "nord", "custom": {}}
        self.assertEqual(self.request("POST", "/api/try", payload, {"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.request("POST", "/api/try", payload, token="nope")[0], 403)
        self.assertEqual(self.path.read_text(), CONFIG)
        status, body, _ = self.request("POST", "/api/try", payload)
        self.assertEqual((status, body["ok"]), (200, True))
        self.assertIn('name = "nord"', self.path.read_text())

    def test_rejects_big_or_bad_bodies(self):
        big = {"Content-Length": str(tl.MAX_BODY + 1)}
        self.assertEqual(self.request("POST", "/api/try", b"", big)[0], 413)
        status, body, _ = self.request("POST", "/api/try", b"[1]")
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])
        self.assertEqual(self.request("POST", "/api/try", b"{", {"Content-Length": "-1"})[0], 400)

    def test_does_not_serve_other_files(self):
        for path in ("/theme_lab.py", "/../theme_lab.py", "/%2e%2e/theme_lab.py", "/palettes.json"):
            self.assertEqual(self.request("GET", path)[0], 404, path)

    @needs_toml
    def test_init_warns_about_malformed_config(self):
        self.path.write_text(CONFIG + "[ui\n")
        status, body, _ = self.request("GET", "/api/init")
        self.assertEqual(status, 200)
        self.assertEqual(body["current"]["name"], "one-dark")
        self.assertIn("TOML", body["warning"])

    def test_falls_back_when_port_is_taken(self):
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            port = taken.getsockname()[1]
            server, _ = tl.serve(self.lab, tl.FALLBACK_TERMINAL, "tok", port=port)
            try:
                self.assertNotEqual(server.server_address[1], port)
            finally:
                server.shutdown()
                server.server_close()


class PopupTest(unittest.TestCase):
    def waits(self, *chunks, hang_up=False):
        """Feed chunks to wait_for_close as key presses; True if it is still waiting."""
        r, w = os.pipe()
        self.addCleanup(os.close, r)
        lab = mock.Mock(done=threading.Event(), status="")
        thread = threading.Thread(target=tl.wait_for_close, args=(r, lab, lambda: None), daemon=True)
        thread.start()
        for chunk in chunks:
            os.write(w, chunk)
            time.sleep(0.05)
        if hang_up:
            os.close(w)
        thread.join(1)
        waiting = thread.is_alive()
        lab.done.set()
        thread.join(1)
        if not hang_up:
            os.close(w)
        return waiting

    def test_q_or_esc_closes(self):
        for key in (b"q", b"\x1b", b"\x03", b"qq"):
            self.assertFalse(self.waits(key), key)

    def test_other_keys_do_not_close(self):
        self.assertTrue(self.waits(b"x", b"\x1b[A"))

    def test_closed_terminal_ends_the_wait(self):
        self.assertFalse(self.waits(hang_up=True))

    def test_browser_needs_a_display_on_linux(self):
        self.assertFalse(tl.can_open_browser("linux", {}))
        self.assertTrue(tl.can_open_browser("linux", {"WAYLAND_DISPLAY": "wayland-0"}))
        self.assertTrue(tl.can_open_browser("darwin", {}))


if __name__ == "__main__":
    unittest.main()
