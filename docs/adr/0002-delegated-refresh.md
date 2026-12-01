# An expired Claude token is refreshed by Claude Code itself

ADR 0001 keeps the poller from ever writing a Claude credential, and that stands. Its price was a Card stuck on a Stale Reading whenever a login went unused for about an hour, and usage from other machines going unseen for that whole time. A second Claude home that is rarely opened was stale most of the day.

So when a poll finds an expired token, it starts Claude Code for a few seconds and lets Claude Code refresh the token, the way it does whenever it starts, into the store it owns. The poller then reads the credential back through its usual read-only path. This is a **Delegated Refresh**: the poller still writes nothing; the program that owns the credential does the write.

## How it runs

- **Only for an expired credential that exists.** A valid token never starts anything, and a home with no credential at all needs a person to sign in.
- **At most once per 30 minutes per home**, whatever the outcome, recorded in `<home>/runcat-refresh.json` before Claude Code starts. A revoked login would otherwise start Claude Code on every poll.
- **Interactive Claude Code on a pseudo-terminal**, because that is the mode that refreshes on start and spends nothing: `claude --safe-mode` (no hooks, plugins, MCP servers, skills or CLAUDE.md), in an empty folder of the poller's own (`~/.local/state/runcat-ai-usage/claude-probe`), with `CLAUDE_CONFIG_DIR` set for any home but `~/.claude`, the auto-updater off, and no prompt ever sent. It types `/status`, which asks for nothing a model answers.
- **The folder-trust question is answered Yes, once per home.** It is asked of a new folder, and its default answer exits. The folder is empty and only the poller uses it.
- **Stopped only once the refreshed credential reads back valid**, plus two seconds, or after 40 seconds if it never does. Stopping it between receiving a new refresh token and storing it would discard the only valid copy, which is a logout. Waiting for the read-back closes that window; the deadline only ends attempts where no refresh happened at all.
- **`RUNCAT_CLAUDE_REFRESH=0` turns it off**, back to ADR 0001's behaviour.

## Considered options

- **Keep the Stale Reading (ADR 0001 as it was).** Safe, but the gap it leaves is the reason for this record.
- **Refresh in the poller.** Rejected by ADR 0001 for reasons that still hold: no safe way to write the Keychain item, and refresh tokens rotate.
- **`claude -p`.** Refreshes, but it is a model request: it spends tokens and counts against the very limits being shown.
- **`claude --bare`.** Never reads OAuth or the Keychain, so it cannot refresh.
- **`claude auth status`.** Reports the login without refreshing the access token.

CodexBar's Claude provider uses the same delegation (an interactive `claude` sent `/status`), only on user request, which is evidence that Claude Code refreshes on start in this mode.

## Consequences

- A `claude` process appears for a few seconds, about once per token lifetime per home. Its effects outside the credential: a trusted-folder entry for the probe folder in that home's config file, and the start counters Claude Code keeps. No session transcript is written, because nothing is sent.
- Concurrent refreshes are Claude Code's own problem, already solved: a refresh started here takes the same lock as one started by the user's own session.
- A login that needs a person (a revoked refresh token) still ends in a Stale Reading, now with a log line every 30 minutes saying Claude Code did not refresh it.
- The flow depends on Claude Code's terminal interface: the trust question's wording, its default answer, and `/status`. A change there makes an attempt fail, never misbehave: it types into nothing, the deadline stops it, and the Card falls back to the Stale Reading as before.
