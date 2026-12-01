"""The SwiftBar view: one menu-bar item per Account.

SwiftBar (https://github.com/swiftbar/SwiftBar) runs each executable in its
plugin folder on a timer and draws what it prints: the first line in the menu
bar, the lines after `---` in its dropdown. Every Account gets a plugin of its
own, a short wrapper that runs `runcat-poll.py menubar <provider> <account>`,
so each is a separate menu-bar item the user can move or hide on its own.

Everything is drawn from the Usage Reading the poller already keeps. A plugin
run sends no request and touches no credential, so it is cheap enough to run
every minute and safe to run while the poller is polling.

Importable implementation, not executable; `runcat-poll.py` is the one entry
point.
"""

from __future__ import annotations

import os
import plistlib
import re
import shlex
import sys
from datetime import datetime, timezone
from pathlib import Path

import runcat_poll as poll

PLUGIN_DIR = poll.HOME / ".config" / "runcat-ai-usage" / "swiftbar"
# Every plugin this writes carries this line, which is how a later run tells its
# own plugins from anything else in the folder.
PLUGIN_MARK = "# runcat-ai-usage plugin"
PLUGIN_EVERY = "1m"
ENTRY_POINT = Path(__file__).resolve().parent / "runcat-poll.py"

# A Reading older than three missed polls at the default interval is shown as
# an estimate rather than a measurement.
STALE_AFTER_S = 15 * 60
# The share left below which the menu-bar number turns orange, then red.
LOW_LEFT = 25
VERY_LOW_LEFT = 10
COLORS = {"low": "#FF9F0A", "very_low": "#FF453A"}
# The Windows the menu-bar number is taken from. A Model-Scoped Window limits
# one model only, so it is in the dropdown but never sets the headline.
HEADLINE_WINDOWS = (poll.SESSION_WINDOW, poll.WEEKLY_WINDOW)


def plain(text):
    """Text SwiftBar draws as written: a `|` would start its parameters and a
    newline would end the line."""
    return str(text).replace("|", "\u00a6").replace("\n", " ")


def headline(reading, hidden):
    """The share left of the tightest Window the menu bar speaks for, or None.

    That is the lowest of the Session and Weekly Windows, since whichever runs
    out first is the one that stops work. A Reading with neither falls back to
    the Windows it does have."""
    shown = [window for window in reading.windows if not poll.is_hidden(window, hidden)]
    main = [window for window in shown if window.id in HEADLINE_WINDOWS] or shown
    return min((poll.left_share(window.used) for window in main), default=None)


def tone(left):
    if left is None:
        return None
    if left <= VERY_LOW_LEFT:
        return COLORS["very_low"]
    if left <= LOW_LEFT:
        return COLORS["low"]
    return None


def window_line(window, labels, now):
    """'현재 세션: 82% 남음 · 재설정 2시간 3분 후' / 'Session: 82% left · reset 2h 3m'"""
    left = poll.left_share(window.used)
    line = f"{poll.window_title(window, labels)}: {labels['left'].format(share=f'{left:g}%')}"
    if window.resets_at is not None and window.resets_at - now > 0:
        countdown = labels["countdown"].format(duration=poll.fmt_duration(window.resets_at - now, labels))
        line += f" · {labels['reset']} {countdown}"
    return plain(line)


def poll_now_line(labels):
    """A menu item that asks launchd to run the poller now. Kickstart without -k
    leaves a poll already running alone rather than killing it mid-request."""
    target = f"gui/{os.getuid()}/{poll.AGENT_LABEL}"
    return (f"{labels['poll_now']} | bash=/bin/launchctl param1=kickstart param2={target} "
            "terminal=false refresh=true")


def render(provider, account, reading, now, labels, hidden=frozenset()):
    """What one Account's plugin prints: the menu-bar line, then the dropdown.

    The Reading is decayed to `now` first, the same as a recovered Card, so a
    Window whose Reset has passed reads as fully left. A Reading older than
    STALE_AFTER_S is marked with a `~` in the menu bar and said to be an
    estimate in the dropdown."""
    heading = poll.CARD_HEADINGS[provider]
    symbol = f"sfimage={heading['symbol']}"
    if reading is None:
        return "\n".join([f"{plain(account)} \u2013 | {symbol}", "---",
                          labels["no_reading"], poll_now_line(labels)])

    current = poll.decay(reading, now)
    left = headline(current, hidden)
    age = max(0.0, now - reading.captured_at)
    stale = age > STALE_AFTER_S
    number = "\u2013" if left is None else f"{'~' if stale else ''}{left:g}%"
    params = [symbol] + ([f"color={tone(left)}"] if tone(left) else [])
    title = " \u00b7 ".join(part for part in (heading["name"], account, reading.plan) if part)

    lines = [f"{plain(account)} {number} | {' '.join(params)}", "---", plain(title)]
    lines += [window_line(window, labels, now) for window in current.windows
              if not poll.is_hidden(window, hidden)]
    lines.append("---")
    lines.append(labels["measured"].format(duration=poll.fmt_duration(age, labels))
                 if age >= 60 else labels["measured_now"])
    if stale:
        lines.append(labels["estimate"])
    lines.append(poll_now_line(labels))
    return "\n".join(lines)


def accounts(environ):
    """(provider, home) for every home the installed agent polls."""
    return ([("claude", home) for home in poll.claude_homes(environ)]
            + [("codex", home) for home in poll.codex_homes(environ)])


def stored_reading(provider, home):
    reading = poll.reading_from_json(poll.load_json(home.reading))
    return reading if reading is not None and reading.provider == provider else None


def menubar_command(args, environ, now):
    if len(args) != 2:
        print("usage: runcat-poll.py menubar <claude|codex> <account>", file=sys.stderr)
        return 2
    provider, account = args
    labels = poll.label_set()
    for kind, home in accounts(environ):
        if kind == provider and home.account == account:
            print(render(provider, account, stored_reading(provider, home), now, labels,
                         poll.hidden_models()))
            return 0
    # SwiftBar shows a plugin that fails as an error icon with no explanation,
    # so an Account the agent no longer polls still says so in the menu bar.
    print("\n".join([f"{plain(account)} ? | sfimage=questionmark.circle", "---",
                     labels["not_polled"]]))
    return 0


def plugin_name(provider, account):
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", account).strip("-") or "account"
    return f"runcat-{provider}-{slug}.{PLUGIN_EVERY}.sh"


def plugin_script(provider, account, python, entry=ENTRY_POINT):
    command = shlex.join([python, str(entry), "menubar", provider, account])
    return "\n".join([
        "#!/bin/sh",
        PLUGIN_MARK,
        "# Written by `runcat-poll.py swiftbar`, which rewrites it; edits here do not last.",
        f"# <swiftbar.title>{account}</swiftbar.title>",
        "# <swiftbar.hideAbout>true</swiftbar.hideAbout>",
        "# <swiftbar.hideRunInTerminal>true</swiftbar.hideRunInTerminal>",
        "# <swiftbar.hideLastUpdated>true</swiftbar.hideLastUpdated>",
        "# <swiftbar.refreshOnOpen>true</swiftbar.refreshOnOpen>",
        f"exec {command}",
        "",
    ])


def write_plugins(folder, environ, python):
    """One plugin per Account whose home exists, in `folder`. Plugins this wrote
    for Accounts no longer polled are removed; nothing else in the folder is
    touched. Returns the names written."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    wanted = {}
    for provider, home in accounts(environ):
        if home.root.is_dir():
            wanted[plugin_name(provider, home.account)] = plugin_script(provider, home.account, python)
    for path in folder.iterdir():
        if path.name not in wanted and path.is_file() and is_ours(path):
            path.unlink()
    for name, script in wanted.items():
        path = folder / name
        if not path.exists() or path.read_text(encoding="utf-8") != script or not os.access(path, os.X_OK):
            poll.write_atomic_text(path, script, 0o755)
    return sorted(wanted)


def is_ours(path):
    try:
        with path.open(encoding="utf-8") as f:
            return PLUGIN_MARK in f.read(400).splitlines()
    except (OSError, ValueError):
        return False


def agent_python():
    """The interpreter the installed agent runs, so a plugin and the poll that
    writes its Reading run on the same Python. The running one otherwise."""
    try:
        with open(poll.AGENT_PLIST, "rb") as f:
            args = plistlib.load(f).get("ProgramArguments")
    except Exception:
        args = None
    if isinstance(args, list) and args and isinstance(args[0], str) and args[0]:
        return args[0]
    return sys.executable


def swiftbar_command(args, environ):
    update = "--update" in args
    rest = [arg for arg in args if arg != "--update"]
    if len(rest) > 1:
        print("usage: runcat-poll.py swiftbar [--update] [folder]", file=sys.stderr)
        return 2
    folder = Path(os.path.expanduser(rest[0])) if rest else PLUGIN_DIR
    if update and not folder.is_dir():
        return 0
    names = write_plugins(folder, environ, agent_python())
    print(f"SwiftBar plugins in {folder}:")
    for name in names:
        print(f"  {name}")
    return 0


def command(name, args):
    environ = poll.agent_environment() or os.environ
    if name == "menubar":
        return menubar_command(args, environ, datetime.now(timezone.utc).timestamp())
    return swiftbar_command(args, environ)
