# Brunner Code Bridge support

Leo Brunner maintains this independent desktop plugin for working with Claude Code from Codex. The optional `codex-team` companion handles requests in the opposite direction.

[Search existing issues](https://github.com/BrunnerLeo/claude-gui-bridge/issues) or [open a support request](https://github.com/BrunnerLeo/claude-gui-bridge/issues/new). A GitHub account is needed to post. Use the same channel for privacy questions about the plugin.

## First checks

- **Missing plugin** — Start a new Codex conversation after installation. In Claude Code, reload the companion with `/reload-plugins` or start a new session.
- **No reply** — Verify that Python 3.9 or later and the destination CLI are available. Sign in directly through the destination app. In the source checkout, run `python3 plugins/claude-code-gui/skills/team/bridge.py doctor` for the Claude CLI or `python3 plugins/codex-team/skills/team/bridge.py doctor` for Codex.
- **Busy chat** — Check local status. Use a different chat for independent reads. Wait for project edits to finish. After a timeout, inspect the conversation and working tree before trying again.
- **Wrong Desktop session** — Stop before typing or sending. Check the visible project and session ID. An expired reservation requires a fresh claim and another ID check.
- **Diff refused** — Select fewer tracked paths and inspect removed lines for secrets. Do not send sensitive material to work around a rejected attachment.

## Reporting problems

Issues are public. Include the plugin version, operating system, CLI versions, the action you tried, expected behavior and a minimal example using invented data. Redact personal details, file paths, session IDs, credentials, source code and transcripts. Never post a private vulnerability, a token, a real prompt or an unredacted screenshot. To arrange a private discussion, first open a generic contact request without sensitive details.

[Setup and usage](README.md) · [Privacy](PRIVACY.md) · [Terms](TERMS.md)
