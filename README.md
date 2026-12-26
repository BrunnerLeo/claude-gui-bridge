# Claude Code and Codex team bridge

From **Codex**, select Claude Code GUI and ask “Work with Claude Code on this project. Have Claude review my changes, then verify the findings.” Name a desktop session if its existing history matters.

From **Claude Code**, use `/codex-team:team Review my current changes with Codex`. In an existing session, use `/reload-plugins` or reopen the session if the command is missing. Both sides can ask questions, request read-only reviews and hand off authorized edits. The initiating agent checks the result.

## How it works

The helpers use Python 3.9+ on macOS and the local CLI accounts. Codex can also use Computer Use with Claude Desktop when the Claude CLI is signed out. The desktop path uses the selected Claude session and its existing permissions. It needs an unlocked desktop. CLI threads are separate from open desktop chats. There is no background sync or automatic forwarding. Each request can consume model usage.

Run from the desired project root. For example, from this repo:

    echo 'Summarize any risks in the current diff.' | python3 plugins/codex-team/skills/team/bridge.py review --channel example
    python3 plugins/claude-code-gui/skills/team/bridge.py doctor

Modes are `ask`, `review`, and `edit`. Use `--new` to replace the saved thread pointer after a successful turn. The local state folder at `~/.local/state/claude-codex-team` stores IDs keyed by directory, target, channel and mode. Each provider keeps its own history. A directory lock serializes helper calls. GUI activity and manual edits are outside the lock. Assign one owner per file. After timeouts check work before retrying. Approval, push and delegation rules are agent instructions. The helper also sets an environment guard against nested calls and selects CLI restrictions per mode.

## Local installation

Run from the repository root with the relevant CLIs on PATH.

    codex plugin marketplace add "$PWD"
    codex plugin add claude-code-gui@claude-gui-local
    claude plugin install codex-team --marketplace "$PWD"

The bundled Claude binary can also install the companion locally. A separate Claude CLI login is optional for desktop use. Never copy account tokens into the bridge.

## Development

Keep both packaged bridge.py copies identical. Run `python3 -m unittest discover -s tests -v` for offline checks. The docs/superpowers files record earlier proposals. This README describes the installed behavior.

### Turn restrictions in 0.2.1

Codex uses read-only mode for questions and reviews. For questions it also disables shell execution, web search, image viewing and generation. Codex may still expose built-in utilities and supply project instructions. The helper rejects answers with unexpected item types after execution. This check cannot prevent a tool call. Use review when project inspection is needed. Both Codex subagent feature flags are disabled for new and resumed turns. Claude CLI questions use an empty tool list. Desktop sessions retain their own settings.

On SIGTERM, SIGHUP, Ctrl-C or timeout the helper kills the CLI process group and waits for the direct child before releasing the lock. This does not undo prior changes, cancel remote work or stop independently detached processes. Check the worktree before retrying.
