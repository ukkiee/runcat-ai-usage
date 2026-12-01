"""The SwiftBar view: one menu-bar item per Account, drawn from its Reading.

What the user reads at a glance is one number per Account, so these tests pin
which number that is, when it is marked as an estimate, and that the plugins
written for SwiftBar follow the homes the agent polls.
"""

import io
import json
import os
import plistlib
import shlex
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import menubar
import runcat_poll as mod  # the tests package puts the repo root on sys.path

NOW = 1784794645.0
HOUR = 3600.0
KO = mod.STRINGS["ko"]
EN = mod.STRINGS["en"]


def reading(*windows, provider="claude", plan="Max 20x", captured_at=NOW):
    return mod.UsageReading(provider=provider, plan=plan,
                            windows=tuple(windows), captured_at=captured_at)


def window(window_id, used, resets_at=None, label=""):
    return mod.Window(id=window_id, used=used, resets_at=resets_at, label=label)


SESSION = window(mod.SESSION_WINDOW, 18.0, NOW + 2 * HOUR)
WEEKLY = window(mod.WEEKLY_WINDOW, 39.0, NOW + 72 * HOUR)
FABLE = window(mod.scoped_window_id("Fable"), 95.0, NOW + 72 * HOUR, "Fable")


def bar(text):
    """The menu-bar line: (what it says, its parameters)."""
    first = text.splitlines()[0]
    words, _, params = first.partition(" | ")
    return words, params.split()


def dropdown(text):
    return text.splitlines()[2:]


class HeadlineTest(unittest.TestCase):
    def test_the_menu_bar_names_the_account_and_the_tightest_window_left(self):
        text = menubar.render("claude", "claude-sub", reading(SESSION, WEEKLY), NOW, KO)

        self.assertEqual(bar(text)[0], "claude-sub 61%")

    def test_a_model_scoped_window_never_sets_the_menu_bar_number(self):
        """It limits one model only; work on the others goes on."""
        text = menubar.render("claude", "claude", reading(SESSION, WEEKLY, FABLE), NOW, KO)

        self.assertEqual(bar(text)[0], "claude 61%")

    def test_a_reading_with_only_a_model_scoped_window_still_has_a_number(self):
        text = menubar.render("claude", "claude", reading(FABLE), NOW, KO)

        self.assertEqual(bar(text)[0], "claude 5%")

    def test_a_window_whose_reset_has_passed_reads_as_fully_left(self):
        text = menubar.render("claude", "claude", reading(SESSION, WEEKLY), NOW + 3 * HOUR, KO)

        self.assertIn("현재 세션: 100% 남음", dropdown(text))

    def test_the_provider_symbol_rides_on_every_menu_bar_line(self):
        claude = menubar.render("claude", "claude", reading(SESSION), NOW, KO)
        codex = menubar.render("codex", "codex", reading(SESSION, provider="codex"), NOW, KO)

        self.assertIn("sfimage=staroflife", bar(claude)[1])
        self.assertIn("sfimage=camera.aperture", bar(codex)[1])

    def test_little_left_turns_the_number_orange_then_red(self):
        def color(used):
            params = bar(menubar.render("claude", "c", reading(window(mod.WEEKLY_WINDOW, used)), NOW, KO))[1]
            return next((p for p in params if p.startswith("color=")), None)

        self.assertIsNone(color(100 - menubar.LOW_LEFT - 1))
        self.assertEqual(color(100 - menubar.LOW_LEFT), f"color={menubar.COLORS['low']}")
        self.assertEqual(color(100 - menubar.VERY_LOW_LEFT), f"color={menubar.COLORS['very_low']}")


class StalenessTest(unittest.TestCase):
    def test_a_fresh_reading_is_a_measurement(self):
        text = menubar.render("claude", "claude", reading(WEEKLY), NOW + 120, KO)

        self.assertEqual(bar(text)[0], "claude 61%")
        self.assertIn("2분 전 측정", dropdown(text))
        self.assertNotIn(KO["estimate"], dropdown(text))

    def test_an_old_reading_is_marked_as_an_estimate(self):
        later = NOW + menubar.STALE_AFTER_S + 60
        text = menubar.render("claude", "claude", reading(WEEKLY), later, KO)

        self.assertEqual(bar(text)[0], "claude ~61%")
        self.assertIn(KO["estimate"], dropdown(text))


class DropdownTest(unittest.TestCase):
    def test_every_window_is_listed_with_its_reset(self):
        text = menubar.render("claude", "claude", reading(SESSION, WEEKLY, FABLE), NOW, KO)

        self.assertEqual(dropdown(text)[:4], [
            "Claude · claude · Max 20x",
            "현재 세션: 82% 남음 · 재설정 2시간 0분 후",
            "주간 한도: 61% 남음 · 재설정 3일 0시간 후",
            "Fable: 5% 남음 · 재설정 3일 0시간 후",
        ])

    def test_english_labels(self):
        text = menubar.render("claude", "claude", reading(SESSION), NOW, EN)

        self.assertIn("Session: 82% left · reset 2h 0m", dropdown(text))
        self.assertIn("measured just now", dropdown(text))

    def test_a_hidden_model_is_left_out(self):
        text = menubar.render("claude", "claude", reading(WEEKLY, FABLE), NOW, KO,
                              frozenset({"fable"}))

        self.assertFalse(any(line.startswith("Fable") for line in dropdown(text)))

    def test_text_that_would_break_swiftbar_lines_is_defused(self):
        """`|` starts SwiftBar's parameters; a plan name carrying one would
        otherwise lose the rest of its line."""
        text = menubar.render("claude", "claude", reading(WEEKLY, plan="Max | Team"), NOW, KO)

        self.assertEqual(dropdown(text)[0], "Claude · claude · Max \u00a6 Team")

    def test_poll_now_kicks_the_installed_agent(self):
        text = menubar.render("claude", "claude", reading(WEEKLY), NOW, KO)

        action = dropdown(text)[-1]
        self.assertTrue(action.startswith(KO["poll_now"] + " | "))
        self.assertIn("param1=kickstart", action)
        self.assertIn(f"param2=gui/{os.getuid()}/{mod.AGENT_LABEL}", action)

    def test_an_account_with_no_reading_yet_says_so(self):
        text = menubar.render("codex", "codex-work", None, NOW, KO)

        self.assertEqual(bar(text)[0], "codex-work \u2013")
        self.assertIn(KO["no_reading"], dropdown(text))


class Case(unittest.TestCase):
    """Two Claude homes and one Codex home on disk, one of them missing."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        for name in (".claude", ".claude-sub", ".codex-work"):
            (self.dir / name).mkdir()
        self.environ = {
            mod.CLAUDE_HOMES_ENV: f"{self.dir / '.claude'},{self.dir / '.claude-sub'}",
            mod.CODEX_HOMES_ENV: f"{self.dir / '.codex-work'},{self.dir / '.codex-gone'}",
        }
        self.plugins = self.dir / "plugins"

    def write(self):
        return menubar.write_plugins(self.plugins, self.environ, "/usr/bin/python3")


class PluginTest(Case):
    def test_one_plugin_per_account_whose_home_exists(self):
        names = self.write()

        self.assertEqual(names, [
            "runcat-claude-claude-sub.1m.sh",
            "runcat-claude-claude.1m.sh",
            "runcat-codex-codex-work.1m.sh",
        ])

    def test_a_plugin_runs_the_entry_point_for_its_account(self):
        self.write()

        script = (self.plugins / "runcat-claude-claude-sub.1m.sh").read_text(encoding="utf-8")
        command = shlex.split(script.splitlines()[-1])
        self.assertEqual(command, ["exec", "/usr/bin/python3", str(menubar.ENTRY_POINT),
                                   "menubar", "claude", "claude-sub"])
        self.assertTrue(script.startswith("#!/bin/sh\n"))
        self.assertTrue(os.access(self.plugins / "runcat-claude-claude-sub.1m.sh", os.X_OK))

    def test_a_plugin_for_an_account_no_longer_polled_is_removed_and_nothing_else(self):
        self.write()
        foreign = self.plugins / "weather.5m.sh"
        foreign.write_text("#!/bin/sh\necho sunny\n", encoding="utf-8")
        self.environ[mod.CLAUDE_HOMES_ENV] = str(self.dir / ".claude")

        names = self.write()

        self.assertNotIn("runcat-claude-claude-sub.1m.sh", names)
        self.assertFalse((self.plugins / "runcat-claude-claude-sub.1m.sh").exists())
        self.assertTrue(foreign.exists())

    def test_plugins_run_on_the_interpreter_the_agent_runs(self):
        plist = self.dir / "agent.plist"
        with plist.open("wb") as f:
            plistlib.dump({"ProgramArguments": ["/usr/bin/python3", "/repo/runcat-poll.py"]}, f)
        original = mod.AGENT_PLIST
        mod.AGENT_PLIST = plist
        self.addCleanup(setattr, mod, "AGENT_PLIST", original)

        self.assertEqual(menubar.agent_python(), "/usr/bin/python3")

    def test_update_does_nothing_until_the_folder_was_set_up(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = menubar.swiftbar_command(["--update", str(self.plugins)], self.environ)

        self.assertEqual(code, 0)
        self.assertFalse(self.plugins.exists())


class MenubarCommandTest(Case):
    def run_command(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = menubar.menubar_command(list(args), self.environ, NOW)
        return code, out.getvalue()

    def test_it_draws_the_named_accounts_stored_reading(self):
        home = mod.ClaudeHome(self.dir / ".claude-sub", "claude-sub")
        mod.write_atomic(home.reading, mod.reading_as_json(reading(SESSION, WEEKLY)))

        code, out = self.run_command("claude", "claude-sub")

        self.assertEqual(code, 0)
        self.assertEqual(bar(out)[0], "claude-sub 61%")

    def test_a_reading_from_the_other_provider_is_not_drawn(self):
        home = mod.ClaudeHome(self.dir / ".claude", "")
        mod.write_atomic(home.reading, mod.reading_as_json(reading(WEEKLY, provider="codex")))

        _code, out = self.run_command("claude", "claude")

        self.assertTrue(bar(out)[0].endswith("\u2013"))

    def test_an_account_the_agent_does_not_poll_still_draws_something(self):
        """SwiftBar shows a failing plugin as an error with no explanation."""
        code, out = self.run_command("claude", "nobody")

        self.assertEqual(code, 0)
        self.assertEqual(bar(out)[0], "nobody ?")


if __name__ == "__main__":
    unittest.main()
