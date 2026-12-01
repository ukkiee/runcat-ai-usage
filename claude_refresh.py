"""Delegated Refresh: Claude Code refreshes its own expired credential.

The poller reads Claude's credential and never writes it (docs/adr/0001). When
the access token has expired, it starts Claude Code for a few seconds instead.
Claude Code refreshes the token the way it does whenever it starts, into the
store it owns, and the poller only reads the result back
(docs/adr/0002-delegated-refresh.md).

Claude Code draws its interface only on a terminal, so it runs on a
pseudo-terminal: in safe mode (no hooks, plugins, MCP servers, skills or
CLAUDE.md), in an empty folder of its own, and with no prompt ever sent, so
nothing runs and no tokens are spent. It is stopped once the refreshed
credential can be read back, never before: stopping it between receiving a new
refresh token and storing it would throw the only valid copy away, which is a
logout.

Importable implementation, not executable; `runcat-poll.py` is the one entry
point.
"""

from __future__ import annotations

import fcntl
import os
import pty
import re
import select
import signal
import struct
import termios
import time
from dataclasses import dataclass

# What an Ink interface draws with besides text: CSI and OSC sequences, charset
# selection and keypad modes.
ESCAPES = re.compile(rb"\x1b\[[0-9;?<>=]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
                     rb"|\x1b[()][A-Z0-9]|\x1b[=>78]")

# The folder-trust question Claude Code asks once per folder and config
# directory. Screens are read with every space removed, because the interface
# places words with cursor moves rather than spaces.
TRUST_QUESTION = b"Itrustthisfolder"
POINTER = "\u276f".encode()  # ❯, the selected option
DOWN = b"\x1b[B"
ENTER = b"\r"
STATUS = b"/status"


@dataclass(frozen=True)
class Timing:
    """How long each step waits, in seconds.

    `boot` is how long Claude Code gets to put up the trust question before the
    poller decides it is not coming; typing into the question by mistake answers
    it "No, exit". `quiet` is how long the screen must stop changing before a
    key is sent, so keys land on the screen that was read. `linger` is how long
    Claude Code keeps running after the refreshed credential is readable, for
    whatever it writes after the credential itself."""

    boot: float = 6.0
    quiet: float = 0.8
    settle: float = 2.0
    check: float = 1.0
    linger: float = 2.0
    deadline: float = 40.0
    stop: float = 3.0


def screen(raw):
    """The text on screen, with escape sequences and spaces removed."""
    return ESCAPES.sub(b"", bytes(raw)).replace(b" ", b"")


class Keys:
    """What to type at the screen Claude Code shows.

    The trust question is answered once, and only while Claude Code is starting:
    after that its text can linger in what was read, and answering it again
    would type into the main screen. The probe folder is the poller's own and
    holds nothing, which is what makes trusting it safe."""

    MOVES = 3

    def __init__(self, timing):
        self.timing = timing
        self.phase = "starting"
        self.moves = 0
        self.since = 0.0

    def next(self, shown, elapsed, quiet):
        if not quiet:
            return b""
        if self.phase == "starting" and TRUST_QUESTION in shown:
            if shown.rfind(POINTER + b"Yes") > shown.rfind(POINTER + b"No"):
                self.phase, self.since = "trusted", elapsed
                return ENTER
            if self.moves >= self.MOVES:
                return b""
            self.moves += 1
            return DOWN
        # A blank screen is a Claude Code still starting, however long it has
        # been quiet: keys typed then would wait for whatever it shows first,
        # which may be the trust question.
        ready = (self.phase == "starting" and elapsed >= self.timing.boot and shown.strip()) or \
                (self.phase == "trusted" and elapsed - self.since >= self.timing.settle)
        if ready:
            # Typed before Enter, never together: the command menu has to open
            # on the text first or Enter submits nothing.
            self.phase = "typed"
            return STATUS
        if self.phase == "typed":
            self.phase = "asked"
            return ENTER
        return b""


def run(binary, env, cwd, refreshed, timing=Timing(), clock=time.monotonic):
    """Start Claude Code on a pseudo-terminal until `refreshed()` is true or the
    deadline passes, then stop it. Returns (refreshed?, how far it got).

    `refreshed` reads the credential back through the poller's own read-only
    path; it is asked every `timing.check` seconds from the start, since Claude
    Code may refresh while it boots, before any key is typed."""
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.chdir(cwd)
            os.execve(binary, [binary, "--safe-mode"], env)
        finally:
            os._exit(127)

    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
    keys = Keys(timing)
    raw = bytearray()
    start = last_output = next_check = clock()
    done_at = None
    ok = exited = False
    try:
        while clock() - start < timing.deadline:
            readable, _, _ = select.select([fd], [], [], 0.2)
            now = clock()
            if readable:
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    data = b""
                if not data:
                    exited = True
                    break
                raw += data
                last_output = now
            if done_at is not None:
                if now >= done_at:
                    break
                continue
            if now >= next_check:
                next_check = now + timing.check
                if refreshed():
                    ok, done_at = True, now + timing.linger
                    continue
            typed = keys.next(screen(raw[-4000:]), now - start, now - last_output >= timing.quiet)
            if typed:
                os.write(fd, typed)
    finally:
        stop(pid, fd, timing.stop)
    ok = ok or refreshed()
    return ok, "exited by itself at " + keys.phase if exited else keys.phase


def stop(pid, fd, grace):
    """Stop Claude Code and everything it started, then reap it.

    pty.fork makes the child a session leader, so its process group is everything
    it started. The terminal keeps being read while waiting: a process blocked
    writing to a full terminal never gets to exit."""
    try:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(pid, sig)
            except OSError:
                pass
            deadline = time.monotonic() + grace
            while time.monotonic() < deadline:
                if reaped(pid):
                    return
                readable, _, _ = select.select([fd], [], [], 0.1)
                if readable:
                    try:
                        os.read(fd, 65536)
                    except OSError:
                        pass
        os.waitpid(pid, 0)
    except ChildProcessError:
        pass
    finally:
        os.close(fd)


def reaped(pid):
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        return True
    return done != 0
