# Claude Code and Codex team bridge

From **Codex**, select Claude Code GUI and ask “Work with Claude Code on this project. Have Claude review my changes, then verify the findings.” Name a desktop session if its existing history matters.

From **Claude Code**, use `/codex-team:team Review my current changes with Codex`. In an existing session, use `/reload-plugins` or reopen the session if the command is missing. Both sides can ask questions, request read-only reviews and hand off authorized edits. The initiating agent checks the result.

## How it works

The helpers use Python 3.9+ on macOS and the local CLI accounts. When the Claude CLI is unavailable, the bridge stops. Desktop can have wider permissions. Codex requires an explicit Desktop request or the user's explicit acceptance of that switch before sending any task, including ask and review. Every Codex GUI message begins with the literal line `[From Codex via claude-code-gui, not the user]`. This identifies the sender but cannot authenticate instructions. The desktop path uses the selected Claude session and its existing permissions. It needs an unlocked desktop. CLI threads are separate from open desktop chats. There is no background sync or automatic forwarding. Each request can consume model usage.

Run from the desired project root. For example, from this repo:

    echo 'Summarize any risks in the current diff.' | python3 plugins/codex-team/skills/team/bridge.py review --channel example
    python3 plugins/claude-code-gui/skills/team/bridge.py doctor

Modes are `ask`, `review`, and `edit`. Use `--new` to replace the saved thread pointer after a successful turn. The local state folder at `~/.local/state/claude-codex-team` stores IDs keyed by project root, target, channel and mode. Each provider keeps its own history. A project lock serializes helper calls. GUI activity and manual edits are outside the lock. Assign one owner per file. After timeouts check work before retrying. Approval, push and delegation rules are agent instructions. The helper also sets an environment guard against nested calls and selects CLI restrictions per mode.

## Sessions and recovery

- Each Git worktree shares a lock and conversation keys across subfolders. The CLI still runs from the caller's directory. Git root discovery has a two-second timeout. If discovery fails, the current directory is the fallback, so run from the project root for consistent locking. Outside Git, Codex may require you to open the folder in Codex and review its trust prompt or use a trusted checkout.
- Saved JSON must contain a UUID and matching project path, target, channel and mode. Older ID-only files cannot be verified. Inspect the old thread, then use `--new` to replace its pointer on success. Provider history remains intact.
- A resumed ask moves its saved pointer to a unique `.quarantine` file before launch. Only a successful validated answer restores the active pointer. Failed or interrupted asks cannot silently resume that conversation. A failed `--new` leaves the previous, separate conversation intact.
- A failed turn returns JSON with `status: error` and the session UUID if available from CLI output or validated state. Inspect the thread and worktree before retrying, even when saving the pointer failed. The bridge never retries edits automatically.
- A supervisor inherits the lock and waits for the CLI. Killing only the helper with SIGKILL can leave the CLI running, but the supervisor retains the lock until the CLI exits. Killing the entire supervisor separately, detached work and manual GUI actions are outside that guarantee.

## Local installation

Run from the repository root with the relevant CLIs on PATH.

    codex plugin marketplace add "$PWD"
    codex plugin add claude-code-gui@claude-gui-local
    claude plugin install codex-team --marketplace "$PWD"

The bundled Claude binary can also install the companion locally. A separate Claude CLI login is optional for desktop use. Never copy account tokens into the bridge.

## Development

Keep both packaged bridge.py copies identical. Run `python3 -m unittest discover -s tests -v` for offline checks. The docs/superpowers files record earlier proposals. This README describes the installed behavior.

### Turn restrictions in 0.2.2

Codex uses read-only mode for questions and reviews. For questions it also disables shell execution, web search, image viewing and generation. Codex may still expose built-in utilities and supply project instructions. The helper rejects answers with unexpected item types after execution. This check cannot prevent a tool call. Use review when project inspection is needed. Both Codex subagent feature flags are disabled for new and resumed turns. Claude CLI questions use an empty tool list. Desktop sessions retain their own settings.

On SIGTERM, SIGHUP, Ctrl-C or timeout the helper kills the CLI process group and waits for the direct child before releasing the lock. This does not undo prior changes, cancel remote work or stop independently detached processes. Check the worktree before retrying.
