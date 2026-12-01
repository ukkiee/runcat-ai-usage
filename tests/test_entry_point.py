"""The executable entry point must keep working exactly where it is.

Installed launchd agents hold the entry point's absolute path, so moving or
removing it would break every existing install on the next tick — silently,
leaving a Card that looks alive while it quietly stops being true. These tests
pin that promise: the path resolves and actually runs a full poll however it is
invoked, and the implementation beside it is importable by name so nothing needs
file-path loading machinery.
"""

import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import runcat_poll  # the tests package puts the repo root on sys.path

REPO = Path(__file__).resolve().parent.parent
ENTRY_POINT = REPO / "runcat-poll.py"
IMPLEMENTATION = REPO / "runcat_poll.py"


class EntryPointTest(unittest.TestCase):
    def test_entry_point_still_lives_at_its_installed_path(self):
        self.assertTrue(
            ENTRY_POINT.is_file(),
            "installed launchd agents point here by absolute path; it must never move",
        )

    def test_entry_point_binds_the_real_main(self):
        namespace = runpy.run_path(str(ENTRY_POINT), run_name="wiring_check")

        self.assertIs(
            namespace.get("main"), runcat_poll.main,
            "the entry point does not reach the implementation's main()",
        )

    def test_entry_point_runs_a_full_poll(self):
        """Run under `__main__` so the guard actually fires, with both Providers
        stubbed. Without this, deleting the guard would leave every test green.

        `main()` now reads the clock once and hands each poll that moment, so the
        stubs take `now` — and record it, turning what would be a TypeError into
        positive proof the clock reaches the seam as one shared number.

        Each Provider is polled once per configured home, each with its own home."""
        polled = []
        claude_homes = [runcat_poll.ClaudeHome(Path("/nowhere/.claude")),
                        runcat_poll.ClaudeHome(Path("/nowhere/.claude-sub"), "claude-sub")]
        homes = [runcat_poll.CodexHome(Path("/nowhere/.codex")),
                 runcat_poll.CodexHome(Path("/nowhere/.codex2"), "codex2")]
        stubs = {
            "claude_poll": lambda home, now: polled.append((f"claude_poll:{home.name}", now)),
            "claude_homes": lambda: claude_homes,
            "codex_poll": lambda home, now: polled.append((f"codex_poll:{home.name}", now)),
            "codex_homes": lambda: homes,
            # The homes are paths only; a home whose directory is gone is skipped.
            "present": lambda home: True,
        }
        for name, stub in stubs.items():
            original = getattr(runcat_poll, name)
            setattr(runcat_poll, name, stub)
            self.addCleanup(setattr, runcat_poll, name, original)

        with self.assertRaises(SystemExit) as finished:
            runpy.run_path(str(ENTRY_POINT), run_name="__main__")

        self.assertIn(finished.exception.code, (None, 0), "a poll must exit successfully")
        self.assertEqual(
            [n for n, _ in polled],
            ["claude_poll:", "claude_poll:claude-sub", "codex_poll:", "codex_poll:codex2"],
            "the entry point did not poll every Claude and every Codex home",
        )
        self.assertTrue(
            all(isinstance(now, float) for _, now in polled),
            "main() must hand each poll a numeric moment, never let it read a global",
        )
        self.assertEqual(
            len({now for _, now in polled}), 1,
            "every poll must render against the one moment the tick read",
        )

    def test_entry_point_resolves_from_an_unrelated_working_directory(self):
        """launchd runs it by absolute path from a directory that is not the repo."""
        result = subprocess.run(
            [sys.executable, "-c",
             f"import runpy; ns = runpy.run_path({str(ENTRY_POINT)!r}, run_name='wiring_check');"
             " assert callable(ns['main'])"],
            cwd="/", capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


    def test_entry_point_exits_with_the_status_main_returns(self):
        """A refused toggle must fail in the shell, not print an error and exit 0."""
        result = subprocess.run(
            [sys.executable, str(ENTRY_POINT), "toggle"],
            cwd="/", capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 2, result.stderr)


class MissingHomeTest(unittest.TestCase):
    def test_a_home_whose_directory_is_gone_is_skipped_and_said_so(self):
        """A home removed from disk but still named in the agent's settings has
        nothing to poll. It used to be reported as a credential problem on every
        run, which hid the actual fix: removing it from the agent's homes."""
        with tempfile.TemporaryDirectory() as tmp:
            there = runcat_poll.CodexHome(Path(tmp), "codex")
            gone = runcat_poll.CodexHome(Path(tmp) / "gone", "codex-sub")
            polled, logs = [], []
            stubs = {
                "claude_homes": lambda: [],
                "codex_homes": lambda: [there, gone],
                "codex_poll": lambda home, now: polled.append(home.name),
                "log": logs.append,
            }
            for name, stub in stubs.items():
                original = getattr(runcat_poll, name)
                setattr(runcat_poll, name, stub)
                self.addCleanup(setattr, runcat_poll, name, original)

            runcat_poll.main([])

        self.assertEqual(polled, ["codex"])
        self.assertIn("codex-sub", " ".join(logs))
        self.assertIn("does not exist", " ".join(logs))


class ImportableImplementationTest(unittest.TestCase):
    def test_implementation_imports_and_works_without_path_machinery(self):
        self.assertTrue(callable(runcat_poll.main))
        # Exercise it, rather than only proving the name resolves.
        self.assertEqual(runcat_poll.codex_window_identity(604800),
                         (runcat_poll.WEEKLY_WINDOW, ""))
        self.assertEqual(runcat_poll.codex_window_identity(18000),
                         (runcat_poll.SESSION_WINDOW, ""))
        self.assertEqual(runcat_poll.label_set("en")["weekly"], "Weekly")

    def test_implementation_name_has_no_hyphen(self):
        """A hyphen is what makes the entry point unimportable; the implementation
        must never acquire one, or the split stops buying anything."""
        self.assertNotIn("-", IMPLEMENTATION.stem)

    def test_implementation_is_not_a_second_executable_path(self):
        """One installed path only. A runnable implementation would let installs
        point at either file and drift apart."""
        for module in (IMPLEMENTATION, REPO / "claude_refresh.py", REPO / "menubar.py"):
            self.assertFalse(
                module.read_text(encoding="utf-8").startswith("#!"),
                f"{module.name} should not carry a shebang",
            )
            self.assertFalse(
                module.stat().st_mode & 0o111,
                f"{module.name} should not be executable",
            )


if __name__ == "__main__":
    unittest.main()
