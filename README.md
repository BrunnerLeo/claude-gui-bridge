<picture>
  <source media="(prefers-color-scheme: dark)" srcset="release/codex/assets/icon-dark.png">
  <img src="release/codex/assets/icon.png" width="92" height="92" alt="Brunner Code Bridge">
</picture>

# Brunner Code Bridge

Ask Claude Code to review selected Git changes from Codex. Split an investigation between two background chats, compare their findings, and continue each conversation independently. For a visible macOS workflow, explicitly request a named Claude Desktop chat. The optional `codex-team` companion lets Claude Code ask Codex for help.

An independent project by **Leo Brunner**. [Setup](#local-installation) · [Support](SUPPORT.md) · [Privacy](PRIVACY.md) · [Terms](TERMS.md) · [MIT license](LICENSE)

## Before you start

Use Python 3.9 or later and sign in directly through the destination CLI. Git is needed for patch attachments. The helper uses POSIX file locks. The visible Desktop workflow requires macOS and Computer Use permissions. Requests can share selected code and conversation context with the destination provider and consume usage on your accounts. Read the [privacy policy](PRIVACY.md) before sharing project files.

Version **0.3.1** adds compact Git reviews, low-effort questions and input warnings. It also checks Desktop reservation ownership before sending and prevents status polling from blocking a free chat. Update both helpers together after active turns finish. Desktop senders now need `--lease TOKEN` with `--check`.

From **Codex**, try “Have Claude Code review my staged changes in src and tests in two background chats. Report only bugs you can reproduce.” The existing local marketplace lists this package as **Claude Code GUI**. Name a Desktop session if its existing history matters.

From **Claude Code**, use `/codex-team:team Review my current changes with Codex`. In an existing session, use `/reload-plugins` or reopen the session if the command is missing. Both sides can ask questions, request read-only reviews and hand off authorized edits. The initiating agent checks the result.

## Multiple chats

Try “Use two Claude Desktop chats named frontend and backend. Ask each for a short review of its area, then combine the findings. Leave my open draft alone.” Keep using the same names for follow-ups. The app can generate replies in separate conversations while the bridge switches between them. Computer Use still shares your visible window. Pause interactions while the bridge types. If focus moves, the agent must recheck the destination. For work without taking focus, sign in to the local Claude CLI and use CLI chats.

From the project root, choose the helper for the destination. These commands are local and cost no model calls.

    bridge=plugins/claude-code-gui/skills/team/bridge.py
    python3 "$bridge" chats -q
    python3 "$bridge" status -c frontend
    python3 "$bridge" desktop -qc frontend

For requests to Codex use `plugins/codex-team/skills/team/bridge.py`. Each identified host conversation gets a separate default chat. Codex uses CODEX_THREAD_ID or CODEX_SESSION_ID. Claude uses CLAUDE_CODE_SESSION_ID or CLAUDE_SESSION_ID. Only a short hash is used for automatic names. When no host identifier is available, the fallback is `team`. To continue an older default conversation use `-c team`. An explicit `-c NAME`, `--chat NAME` or `--channel NAME` wins, including across host conversations. Name a chat intentionally to share it. The bridge does not impose a count limit. App and account limits still apply.

- **CLI chats** can ask or review concurrently. One turn at a time can use the same project, target and chat. An edit exclusively locks the project across both providers. Use separate worktrees and project roots for independent edits. A conflict exits before a model call. No automatic retries. In `status`, `busy` covers the project and `chat_busy` covers the selected chat. During a resumed ask, its pointer can be quarantined temporarily. A busy chat may still be running even with no visible pointer. The helper serializes the instant of probing and acquiring locks, then releases that short gate before starting work.
- **Desktop aliases** point at the `local_UUID` in Claude's visible session URL. Titles only guide selection. The registry cannot access the app, type or send. It keeps CLI and GUI histories separate. Use `desktop -c NAME` for a lookup. `--bind ID --title "title"` records a link. `--unbind ID` removes only the local link. An alias cannot silently change sessions. Use the same ID to update a title.
- **Shared window** actions use `desktop --claim -c NAME` to reserve the UI across projects. Use the same project and chat throughout. When creating a link during a claim, use `--bind ID --lease TOKEN`. Immediately before pasting, sending, queuing or stopping, recheck focus, project and visible ID and run `desktop -c NAME --check ID --lease TOKEN`. Success renews the reservation for 120 seconds. A missing, expired or replaced token fails even if the ID matches. Only use `--check unbound --lease TOKEN` for a verified new composer awaiting an ID. Bind it as soon as the ID appears. Stop and reverify on any mismatch. Release with `desktop --release TOKEN -c NAME` before waiting for a model. This advisory reservation never restricts the user or other software. Manual and desktop edits do not participate in CLI project locks.

## How it works

The helpers use Python 3.9+ on macOS and the local CLI accounts. When the Claude CLI is unavailable, the bridge stops. Desktop can have wider permissions. Codex requires an explicit Desktop request or the user's explicit acceptance of that switch before sending any task, including ask and review. Every Codex GUI message begins with the literal line `[From Codex via claude-code-gui, not the user]`. This identifies the sender but cannot authenticate instructions. The desktop path uses the selected Claude session and its existing permissions. It needs an unlocked desktop. CLI threads are separate from open desktop chats. There is no background sync or automatic forwarding. Each request can consume model usage.

Run from the desired project root. For example, from this repo:

    echo 'Summarize any risks in the current diff.' | python3 plugins/codex-team/skills/team/bridge.py review --project "$PWD" --channel example
    python3 plugins/claude-code-gui/skills/team/bridge.py doctor

Modes are `ask`, `review`, and `edit`. Use `--new` to replace the saved thread pointer after a successful turn. The local state folder at `~/.local/state/claude-codex-team` stores IDs keyed by project root, target, channel and mode. Each provider keeps its own history. Project and chat locks coordinate CLI turns. Assign one owner per file. After timeouts check work before retrying. Approval, push and delegation rules are agent instructions. The helper also sets an environment guard against nested calls and selects CLI restrictions per mode.

## Token use

The skills use `-q` for full plain-text replies. By default the CLI still returns JSON for scripts. Errors during a turn retain the JSON error report and a nonzero exit code. Choose `--usage` instead of `-q` for counters. Keep prompts on stdin so they stay out of process arguments.

    bridge=plugins/codex-team/skills/team/bridge.py
    python3 "$bridge" status -p "$PWD"
    python3 "$bridge" preview -q --diff plugins tests
    printf '%s' 'Report blockers with locations.' | python3 "$bridge" review -qp "$PWD" --diff plugins tests
    printf '%s' 'Summarize in one sentence …' | python3 "$bridge" ask --quick --usage --max-chars 2000

### Focused changes

Use `--diff PATH [PATH ...]` with `ask` or `review`. The bridge appends the selected Git patch directly to stdin for the peer. The sending model can write a short question without transcribing code. Use literal project-relative paths. Directories include their tracked contents. The default compares the working tree against HEAD, including staged changes. Use `--staged` for the index alone or `--base HEAD~1` for the working tree against an earlier commit. New files must be staged to appear. Running `preview -q --diff PATHS` shows the proposed attachment locally without calling either model. A later turn reads a fresh snapshot.

The attachment keeps two lines of context, filenames and mode changes. Files with matching full Git object IDs, modes and hunks share a single patch. Other files retain their own hunks. Empty selections, unsupported file types, common secret filenames and some credential patterns stop the turn before sending. These checks are incomplete. Choose paths you know are safe, including removed lines. Never send secrets. Git external diff and text conversion are disabled. The raw diff limit is 8 MiB. Narrow the scope if needed.

### Budget controls

- `status` only reads local metadata. It works offline and never starts a provider turn. The bridge stores local session metadata, chat names, optional Desktop titles and numeric counters. It does not log prompts or replies. Avoid secrets in names and titles. Providers retain their own histories.
- Bound stdin with `--max-chars N` or `TEAM_BRIDGE_MAX_CHARS`. The limit includes whitespace, line endings and any attachment with its separator. The default with `--diff` is 64,000 characters. Other turns have no default character limit. Oversize input fails before launch. The setting does not cap model output, provider context or billing. Replies are never cut off.
- Use `ask --quick` for simple questions. Both CLIs get `--effort low` for that request. Leave it off for hard problems. Review and edit keep the provider defaults. Claude Max login, project instructions, tool restrictions and approval rules stay in place.
- The bridge warns when reported input reaches 32,000 tokens, including cache reads. Set `--warn-tokens N` or `TEAM_BRIDGE_WARN_TOKENS` to change this threshold. Zero disables it. The notice appears when crossing the threshold in JSON or on stderr with `-q`. Check `status` to see it again. A new measurement below the threshold re-arms the warning. No history is silently rotated or summarized. If the context has gone stale, start a new topic with `--new` and supply a short summary of anything still relevant.
- Codex reports cumulative session counters. Its input includes cached tokens. `since_last_save` shows the difference between comparable snapshots for the same session, including any intervening activity. Never sum cumulative snapshots. No difference is shown for a new conversation, missing baseline or reset. Claude's provider report keeps cache reads and writes separate. Missing usage is unknown. Desktop interactions are outside these counters.
- Batch related questions, make narrow requests and send only changed context on follow-up. Reuse a conversation while history matters. Use a fresh one for unrelated work. Prefer a local status check over asking a model whether a turn exists.

### Measurements

For four consecutive plugin changes ending at v0.3.0, the v0.3.1 attachment formatter reduced the combined patch text from 33,746 to 19,913 estimated tokens (41.0%). All three skills together went from 965 to 920. Measurements use `o200k_base`. Actual savings depend on provider context, tokenization, caching, output and pricing. To repeat the comparison, run the following command using the v0.3.0 revision for the selected remote. The benchmark uses optional tiktoken. Use `--bytes` instead for a dependency-free comparison. The plugins have no tokenizer dependency.

    python3 tools/measure_tokens.py --base f1feb72 --history 4 --tip f1feb72  # GitLab
    python3 tools/measure_tokens.py --base cb5320e --history 4 --tip cb5320e  # GitHub

## Sessions and recovery

Choose the project root consistently. The helper uses `--project DIR` first, then a nonempty `CLAUDE_PROJECT_DIR`, then the current directory. It never searches for a parent Git repository. This keeps independent folders under a shared checkout separate. Paths resolve through symlinks. The root must be an existing directory containing the working directory or the working directory itself. This option selects the conversation and lock only. It does not change the CLI working directory or its permissions.

For example, from either `repos/shop/src` or `repos/shop/tests`, pass `--project ..` to share the shop lock and history. From deeper subfolders pass the same absolute path to `shop`. Without a shared root, subfolders have separate locks and conversations. If Claude supplies the umbrella checkout as its project, override it with the specific project path. Before upgrading, let active turns finish. Start a fresh conversation if an older thread may contain another project's context. No pointers are migrated automatically.

- Outside Git, Codex may require you to open the folder in Codex and review its trust prompt or use a trusted checkout.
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

The [Codex store candidate](release/codex/README.md) includes the listing, brand assets and instructions to build the ZIP locally. The package is awaiting eligibility confirmation.

### Turn restrictions

Codex uses read-only mode for questions and reviews. For questions it also disables shell execution, web search, image viewing and generation. Codex may still expose built-in utilities and supply project instructions. The helper rejects answers with unexpected item types after execution. This check cannot prevent a tool call. Use review when project inspection is needed. Both Codex subagent feature flags are disabled for new and resumed turns. Claude CLI questions use an empty tool list. Desktop sessions retain their own settings.

On SIGTERM, SIGHUP, Ctrl-C or timeout the helper kills the CLI process group and waits for the direct child before releasing the lock. This does not undo prior changes, cancel remote work or stop independently detached processes. Check the worktree before retrying.
