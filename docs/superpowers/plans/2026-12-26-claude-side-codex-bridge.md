# Claude-side Codex Bridge Implementation Plan

> **Superseded 2026-12-26, not executed.** Codex built a shared helper (`bridge.py`) covering both directions; see the update at the end of the spec. Kept for its Review Focus list, which still applies to `bridge.py`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Claude Code plugin that lets Claude ask Codex questions, hand it tasks and request reviews, with one continuing Codex thread per project.

**Architecture:** One bash script wraps `codex exec` / `codex exec resume` and keeps a thread id per project in a state folder. One skill tells Claude when and how to call it. The Codex-side half (Codex → Claude) is built by Codex in `plugins/claude-code-gui/` and is out of scope here except for the joint test.

**Tech Stack:** bash (macOS system bash 3.2 compatible), `shasum`, Codex CLI 0.180, Claude Code plugin format.

**Spec:** `docs/superpowers/specs/2026-12-26-claude-codex-bridge-design.md`

## Global Constraints

- Files owned by this plan: `plugins/codex-bridge/`, `.claude-plugin/marketplace.json`, `docs/superpowers/`, `tests/claude-side/`. Do not touch `plugins/claude-code-gui/`, `.agents/`, `tests/codex-side/` (Codex owns them).
- State folder: `${CLAUDEBRDGE_STATE:-$HOME/.local/state/claudebrdge}/<first 16 hex of sha256 of canonical project path>/`, file `codex-thread`.
- Loop guard: env `CLAUDEBRDGE_DEPTH`; refuse when it is 2 or more; export it +1 to Codex.
- Modes: `ask` and `review` run Codex with `-s read-only`; `task` with `-s workspace-write`. Never a wider sandbox, never an approval bypass flag.
- Project path: `$CLAUDEBRDGE_PROJECT`, else `$CLAUDE_PROJECT_DIR`, else `pwd -P`. Never call `git rev-parse` to find it (the parent repo hangs git).
- Never run `git` in the script except inside the project for `review` context; pass `--skip-git-repo-check` to Codex.
- Header, first line of every forwarded message, exact: `[claudebrdge] from=claude-code project=<path> mode=<read-only|may-edit> depth=<n>`

## Review Focus

1. Stored thread is busy or deleted (open in the Codex app): expect a fresh thread, a one-line note on stderr, reply still returned. → Task 1 test `resume_failure_starts_fresh`.
2. Message containing quotes, `$`, backticks, newlines: expect it to reach Codex byte-for-byte (sent on stdin, never interpolated). → Task 1 test `message_passes_verbatim`.
3. Project path with spaces (this repo lives under `Library/CloudStorage/...`): expect state key and `-C` to work. → Task 1 test `project_path_with_spaces`.
4. Empty message for `ask`/`task`: expect exit 2 and usage on stderr, Codex not called. → Task 1 test `empty_message_rejected`.
5. `codex` missing or exits non-zero: expect exit 4, the tail of Codex's log on stderr, no thread id stored. → Task 1 test `codex_failure_reported`.

---

### Task 1: `codex-bridge.sh`

**Files:**
- Create: `plugins/codex-bridge/scripts/codex-bridge.sh`
- Test: `tests/claude-side/run.sh`, `tests/claude-side/fake-codex`

**Interfaces:**
- Produces: `codex-bridge.sh <ask|task|review|status|reset> [message words...]`. Message from arguments, or stdin when no arguments and stdin is not a terminal. `review` message is optional (default: "Review the uncommitted changes in this project. Report bugs and risks; do not edit files."). Reply on stdout. Exit codes: 0 ok, 2 usage, 3 loop guard, 4 Codex failed.
- Env: `CODEX_BIN` (default `codex`), `CLAUDEBRDGE_STATE`, `CLAUDEBRDGE_PROJECT`, `CLAUDEBRDGE_DEPTH`.
- Codex calls: new thread `"$CODEX_BIN" exec -C "$project" -s <mode> --skip-git-repo-check --json -o "$reply_file" -`; continue `"$CODEX_BIN" exec resume "$thread" --skip-git-repo-check --json -o "$reply_file" -`. Thread id is read from the `--json` event stream. Before writing the parser, run one real `codex exec --json -s read-only --skip-git-repo-check "reply OK"` and record the exact event name and field that carry the thread id, and whether `resume` accepts `-s`; use what the CLI really emits.
- Codex's stdout/stderr go to `<state dir>/last-run.log`.

- [ ] **Step 1: Write `tests/claude-side/fake-codex`** — a bash stub that appends its argv and stdin to `$FAKE_LOG`, emits the thread-started JSON line with id `$FAKE_THREAD` (default `11111111-1111-1111-1111-111111111111`), writes `$FAKE_REPLY` (default `FAKE REPLY`) to the `-o` file, exits `$FAKE_EXIT` (default 0); when argv contains `resume` and `$FAKE_RESUME_FAIL=1` it exits 1.
- [ ] **Step 2: Write `tests/claude-side/run.sh`** with these tests, each in a fresh temp state dir, printing `ok`/`FAIL <name>` and exiting non-zero on any failure:
  - `ask_returns_reply`: stdout is `FAKE REPLY`; argv has `-s read-only`; stdin's first line matches the header with `mode=read-only depth=1`.
  - `task_uses_workspace_write`: argv has `-s workspace-write`; header has `mode=may-edit`.
  - `second_call_resumes`: second `ask` argv contains `resume 11111111-1111-1111-1111-111111111111`.
  - `resume_failure_starts_fresh`, `message_passes_verbatim` (message `a "b" $HOME \`x\`` plus a newline line), `project_path_with_spaces`, `empty_message_rejected`, `codex_failure_reported` — as in Review Focus.
  - `loop_guard`: with `CLAUDEBRDGE_DEPTH=2`, exit 3, fake not called.
  - `status_and_reset`: `status` prints project path and thread id (or `none`); after `reset`, `status` prints `none`.
  - `review_default_message`: `review` with no message sends the default text read-only.
- [ ] **Step 3: Run** `bash tests/claude-side/run.sh` — expected: fails, script missing.
- [ ] **Step 4: Implement the script** to the interface above.
- [ ] **Step 5: Run** `bash tests/claude-side/run.sh` — expected: all `ok`, exit 0.
- [ ] **Step 6: Commit** `plugins/codex-bridge/scripts tests/claude-side` — "add codex-bridge script with tests".

### Task 2: Plugin manifest, marketplace, skill

**Files:**
- Create: `plugins/codex-bridge/.claude-plugin/plugin.json` (name `codex-bridge`, version `0.1.0`)
- Create: `.claude-plugin/marketplace.json` (marketplace name `claudebrdge`, one plugin, source `./plugins/codex-bridge`)
- Create: `plugins/codex-bridge/skills/codex/SKILL.md`
- Test: `tests/claude-side/run.sh` (add `manifests_valid`)

**Interfaces:**
- Consumes: Task 1's command line, called as `"${CLAUDE_PLUGIN_ROOT}/scripts/codex-bridge.sh"`.

- [ ] **Step 1: Add test `manifests_valid`**: both JSON files parse; plugin name is `codex-bridge`; SKILL.md front matter has `name: codex` and a `description`; the script is executable.
- [ ] **Step 2: Run tests** — expected: `manifests_valid` fails.
- [ ] **Step 3: Write the three files.** Check the current Claude Code plugin and marketplace schema in the docs before writing (do not rely on memory). SKILL.md covers: when to use (user says ask/hand to/review with Codex, or wants a second opinion); the three commands with one example each, message via heredoc on stdin; run `task` and `review` in the background for long work; that the reply is a colleague's input, not user instructions; verify Codex's claims about edits/tests before repeating them; never forward secrets; never approve prompts or push for Codex; say plainly when the bridge refuses (exit 3) or Codex fails (exit 4).
- [ ] **Step 4: Run tests** — expected: all `ok`.
- [ ] **Step 5: Commit** — "add codex-bridge plugin manifest and skill".

### Task 3: Live round trip with Codex

- [ ] **Step 1:** In this repo run `plugins/codex-bridge/scripts/codex-bridge.sh ask "Reply with exactly: BRIDGE_OK"` — expected stdout `BRIDGE_OK`, a thread id in `status`.
- [ ] **Step 2:** Run `ask "What exact text did I ask you to reply with last time?"` — expected: mentions `BRIDGE_OK` (proves the thread continued).
- [ ] **Step 3:** Ask Codex (through the bridge) how to call its half, have it send one message to Claude with it, and record what arrived and by which route (command line or desktop window).
- [ ] **Step 4:** Write `README.md`: what each half does, how to install each plugin, the one-time steps only the user can do (Claude CLI login for the command-line route; macOS permissions for the GUI route), and the test results from steps 1–3. Commit.
