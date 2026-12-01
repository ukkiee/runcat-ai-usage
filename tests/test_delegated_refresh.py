"""Delegated Refresh: an expired Claude token is refreshed by Claude Code itself.

The poller never writes a Claude credential (docs/adr/0001), so the only way to
a fresh token is to let Claude Code do what it does whenever it starts. These
tests pin when that happens, that it happens at most once per cooldown, and that
Claude Code is stopped only once the refreshed credential can be read back
(docs/adr/0002). Claude Code itself is never started: a stand-in script plays it
on a real pseudo-terminal.
"""

import json
import os
import stat
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

import claude_refresh
import runcat_poll as mod  # the tests package puts the repo root on sys.path

NOW = 1784794645.0
FAST = claude_refresh.Timing(boot=0.4, quiet=0.15, settle=0.2, check=0.1,
                             linger=0.1, deadline=3.0, stop=1.0)
# Captured before any test stands in for it.
REFRESH_ENABLED = mod.claude_refresh_enabled

TRUST_ON_NO = "Quick safety check\n\u276f No, exit\n  Yes, I trust this folder\n".encode()
TRUST_ON_YES = "Quick safety check\n  No, exit\n\u276f Yes, I trust this folder\n".encode()


def squeeze(text):
    return claude_refresh.screen(text)


class KeysTest(unittest.TestCase):
    """What gets typed at which screen, without a terminal."""

    def setUp(self):
        self.keys = claude_refresh.Keys(FAST)

    def test_nothing_is_typed_while_the_screen_is_still_changing(self):
        self.assertEqual(self.keys.next(squeeze(TRUST_ON_NO), 5.0, quiet=False), b"")

    def test_the_trust_question_is_answered_yes_however_it_opens(self):
        """"No, exit" is selected when the question opens, and Enter on it ends
        Claude Code. The pointer is moved to Yes first."""
        self.assertEqual(self.keys.next(squeeze(TRUST_ON_NO), 1.0, True), claude_refresh.DOWN)
        self.assertEqual(self.keys.next(squeeze(TRUST_ON_NO + TRUST_ON_YES), 1.5, True),
                         claude_refresh.ENTER)

    def test_the_trust_question_is_answered_only_once(self):
        """Its text lingers in what was read after it is gone; answering it again
        would type into the main screen."""
        self.keys.next(squeeze(TRUST_ON_YES), 1.0, True)

        self.assertEqual(self.keys.next(squeeze(TRUST_ON_YES), 1.1, True), b"")
        self.assertEqual(self.keys.next(squeeze(TRUST_ON_YES), 1.0 + FAST.settle + 0.01, True),
                         claude_refresh.STATUS)

    def test_the_pointer_stops_moving_when_yes_never_comes(self):
        typed = [self.keys.next(squeeze(TRUST_ON_NO), t, True) for t in (1, 2, 3, 4, 5)]

        self.assertEqual(typed.count(claude_refresh.DOWN), claude_refresh.Keys.MOVES)
        self.assertNotIn(claude_refresh.ENTER, typed)

    def test_nothing_is_typed_at_a_blank_screen_however_long_it_waits(self):
        """Keys typed before Claude Code draws anything wait for its first
        screen, and if that is the trust question, Enter answers "No, exit"."""
        self.assertEqual(self.keys.next(b"", FAST.boot * 10, True), b"")

    def test_without_a_trust_question_status_is_typed_once_boot_has_passed(self):
        main = b"Welcome back\n> "
        self.assertEqual(self.keys.next(squeeze(main), FAST.boot - 0.1, True), b"")
        self.assertEqual(self.keys.next(squeeze(main), FAST.boot, True), claude_refresh.STATUS)
        self.assertEqual(self.keys.next(squeeze(main), FAST.boot + 1, True), claude_refresh.ENTER)
        self.assertEqual(self.keys.next(squeeze(main), FAST.boot + 2, True), b"")


# Plays Claude Code: asks the trust question, then waits for /status, and
# "refreshes" by writing a file into its folder when the command arrives. Every
# argument and the config dir it saw are recorded beside it.
STAND_IN = textwrap.dedent('''\
    #!/usr/bin/python3
    import json, os, signal, sys, time, tty
    mode = os.environ.get("STAND_IN_MODE", "")
    if mode == "stubborn":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    with open("seen.json", "w") as f:
        json.dump({"argv": sys.argv[1:], "config": os.environ.get("CLAUDE_CONFIG_DIR")}, f)
    tty.setraw(0)
    out = sys.stdout.buffer
    def draw(on_yes):
        out.write("\\x1b[2JQuick safety check\\r\\n".encode())
        out.write(("  No, exit" if on_yes else "\\u276f No, exit").encode() + b"\\r\\n")
        out.write(("\\u276f Yes, I trust this folder" if on_yes else "  Yes, I trust this folder").encode())
        out.flush()
    if mode == "quits":
        sys.exit(0)
    draw(False)
    typed, on_yes, trusted = b"", False, False
    while True:
        typed += os.read(0, 64)
        if not trusted:
            if b"\\x1b[B" in typed:
                on_yes, typed = True, b""
                draw(True)
            elif b"\\r" in typed:
                if not on_yes:
                    sys.exit(1)
                trusted, typed = True, b""
                out.write(b"\\x1b[2JWelcome back\\r\\n> "); out.flush()
        elif b"/status" in typed and b"\\r" in typed:
            if mode != "never":
                open("refreshed", "w").close()
            out.write(b"\\r\\nLogin method: Claude account  Esc to close"); out.flush()
            typed = b""
''')


class RunTest(unittest.TestCase):
    """The terminal plumbing, end to end, against the stand-in."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.binary = self.dir / "claude"
        self.binary.write_text(STAND_IN, encoding="utf-8")
        self.binary.chmod(self.binary.stat().st_mode | stat.S_IXUSR)

    def run_stand_in(self, mode=""):
        env = dict(os.environ, STAND_IN_MODE=mode, CLAUDE_CONFIG_DIR=str(self.dir))
        started = time.monotonic()
        result = claude_refresh.run(str(self.binary), env, str(self.dir),
                                    lambda: (self.dir / "refreshed").exists(), FAST)
        return result, time.monotonic() - started

    def seen(self):
        return json.loads((self.dir / "seen.json").read_text(encoding="utf-8"))

    def test_it_trusts_the_folder_asks_for_status_and_reports_the_refresh(self):
        (ok, reached), _ = self.run_stand_in()

        self.assertTrue(ok)
        self.assertEqual(reached, "asked")
        self.assertEqual(self.seen(), {"argv": ["--safe-mode"], "config": str(self.dir)})

    def test_without_a_refresh_it_gives_up_at_the_deadline(self):
        (ok, reached), took = self.run_stand_in("never")

        self.assertFalse(ok)
        self.assertEqual(reached, "asked")
        self.assertGreaterEqual(took, FAST.deadline)

    def test_a_process_that_ignores_sigterm_is_killed(self):
        (ok, _), took = self.run_stand_in("stubborn")

        self.assertTrue(ok)
        self.assertLess(took, FAST.deadline, "it must not wait out the deadline once refreshed")

    def test_a_process_that_exits_by_itself_is_reported_as_such(self):
        (ok, reached), _ = self.run_stand_in("quits")

        self.assertFalse(ok)
        self.assertIn("exited by itself", reached)


class PolicyCase(unittest.TestCase):
    """A Claude home whose token has expired, with Claude Code stood in for."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = mod.ClaudeHome(Path(self.tmp.name) / ".claude-sub", "claude-sub")
        self.home.root.mkdir()
        self.logs, self.runs, self.fetched = [], [], []
        self.credential = {"accessToken": "old", "expiresAt": NOW * 1000 - 1,
                           "rateLimitTier": "default_claude_max_20x"}
        self.refreshes = True

        self.patch("log", self.logs.append)
        self.patch("CLAUDE_REFRESH_DIR", Path(self.tmp.name) / "probe")
        self.patch("find_claude", lambda environ=None: "/stand-in/claude")
        self.patch("claude_read_token", lambda _home: dict(self.credential))
        self.patch("claude_refresh_enabled", lambda environ=None: True)
        self.patch("http_get_json", self.fetch)
        original_run = claude_refresh.run
        claude_refresh.run = self.run_claude
        self.addCleanup(setattr, claude_refresh, "run", original_run)

    def patch(self, name, value):
        original = getattr(mod, name)
        setattr(mod, name, value)
        self.addCleanup(lambda: setattr(mod, name, original))

    def run_claude(self, binary, env, cwd, refreshed, *args, **kwargs):
        self.runs.append({"binary": binary, "env": env, "cwd": cwd})
        if self.refreshes:
            self.credential = dict(self.credential, accessToken="new",
                                   expiresAt=(time.time() + 8 * 3600) * 1000)
        return refreshed(), "asked"

    def fetch(self, url, headers, timeout=15):
        self.fetched.append(headers["Authorization"])
        return 200, {"limits": [{"kind": "session", "percent": 10}]}

    def marker(self):
        return json.loads(self.home.refresh_marker.read_text(encoding="utf-8"))

    @property
    def log_text(self):
        return " ".join(self.logs)


class PolicyTest(PolicyCase):
    def test_an_expired_token_is_refreshed_by_claude_code_and_the_poll_goes_live(self):
        mod.claude_poll(self.home, NOW)

        self.assertEqual(len(self.runs), 1)
        self.assertEqual(self.fetched, ["Bearer new"])
        self.assertTrue(self.home.card.exists())
        self.assertEqual(self.marker(), {"at": NOW, "outcome": "refreshed"})
        self.assertIn("Claude Code refreshed it", self.log_text)

    def test_claude_code_runs_in_the_probe_folder_on_this_homes_config_dir(self):
        mod.claude_poll(self.home, NOW)

        run = self.runs[0]
        self.assertEqual(run["cwd"], str(mod.CLAUDE_REFRESH_DIR))
        self.assertTrue(mod.CLAUDE_REFRESH_DIR.is_dir())
        self.assertEqual(run["env"]["CLAUDE_CONFIG_DIR"], str(self.home.root))

    def test_a_refresh_that_does_not_come_falls_back_to_the_stale_reading(self):
        self.refreshes = False

        mod.claude_poll(self.home, NOW)

        self.assertEqual(self.fetched, [])
        self.assertEqual(self.marker()["outcome"], "asked")
        self.assertIn("did not refresh it", self.log_text)
        self.assertIn("token expired/absent", self.log_text)

    def test_claude_code_is_started_at_most_once_per_cooldown(self):
        """Whatever the outcome: a login that needs a person would otherwise
        start Claude Code on every poll."""
        self.refreshes = False

        mod.claude_poll(self.home, NOW)
        mod.claude_poll(self.home, NOW + mod.CLAUDE_REFRESH_COOLDOWN_S - 1)
        self.assertEqual(len(self.runs), 1)

        mod.claude_poll(self.home, NOW + mod.CLAUDE_REFRESH_COOLDOWN_S)
        self.assertEqual(len(self.runs), 2)

    def test_an_attempt_that_never_finished_still_counts_toward_the_cooldown(self):
        mod.write_atomic(self.home.refresh_marker, {"at": NOW - 60, "outcome": "started"})

        mod.claude_poll(self.home, NOW)

        self.assertEqual(self.runs, [])

    def test_a_valid_token_never_starts_claude_code(self):
        self.credential["expiresAt"] = NOW * 1000 + 60_000

        mod.claude_poll(self.home, NOW)

        self.assertEqual(self.runs, [])
        self.assertEqual(self.fetched, ["Bearer old"])

    def test_a_home_with_no_credential_at_all_never_starts_claude_code(self):
        """Nothing to refresh: the login itself is missing, and only a person
        can sign in."""
        self.patch("claude_read_token", lambda _home: None)

        mod.claude_poll(self.home, NOW)

        self.assertEqual(self.runs, [])

    def test_it_can_be_turned_off(self):
        self.patch("claude_refresh_enabled", REFRESH_ENABLED)
        before = os.environ.get(mod.CLAUDE_REFRESH_ENV)
        os.environ[mod.CLAUDE_REFRESH_ENV] = "0"
        self.addCleanup(lambda: os.environ.__setitem__(mod.CLAUDE_REFRESH_ENV, before)
                        if before is not None else os.environ.pop(mod.CLAUDE_REFRESH_ENV, None))

        mod.claude_poll(self.home, NOW)

        self.assertEqual(self.runs, [])

    def test_without_a_claude_command_it_says_so_and_waits_out_the_cooldown(self):
        self.patch("find_claude", lambda environ=None: None)

        mod.claude_poll(self.home, NOW)

        self.assertEqual(self.runs, [])
        self.assertEqual(self.marker()["outcome"], "no claude command")
        self.assertIn("no claude command", self.log_text)


class SettingsTest(unittest.TestCase):
    def test_turning_it_off_takes_the_usual_spellings(self):
        for value in ("0", "off", "false", "no", " OFF "):
            self.assertFalse(mod.claude_refresh_enabled({mod.CLAUDE_REFRESH_ENV: value}), value)
        for value in ("", "1", "on"):
            self.assertTrue(mod.claude_refresh_enabled({mod.CLAUDE_REFRESH_ENV: value}), value)

    def test_the_default_home_runs_without_a_config_dir(self):
        """~/.claude is Claude Code's default; naming it would hash to a
        different Keychain item than the one it actually uses."""
        env = mod.claude_refresh_env(mod.ClaudeHome(mod.CLAUDE_DEFAULT_HOME),
                                     {"CLAUDE_CONFIG_DIR": "/elsewhere", "PATH": "/usr/bin"})

        self.assertNotIn("CLAUDE_CONFIG_DIR", env)
        self.assertEqual(env["PATH"], "/usr/bin")

    def test_variables_from_an_enclosing_session_are_dropped(self):
        home = mod.ClaudeHome(Path("/Users/someone/.claude-sub"), "claude-sub")
        env = mod.claude_refresh_env(home, {"CLAUDECODE": "1", "CLAUDE_CODE_ENTRYPOINT": "cli",
                                            "HOME": "/Users/someone"})

        self.assertEqual(env["CLAUDE_CONFIG_DIR"], "/Users/someone/.claude-sub")
        self.assertNotIn("CLAUDECODE", env)
        self.assertNotIn("CLAUDE_CODE_ENTRYPOINT", env)
        self.assertEqual(env["DISABLE_AUTOUPDATER"], "1")


if __name__ == "__main__":
    unittest.main()
