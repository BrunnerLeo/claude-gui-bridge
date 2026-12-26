# Brunner Code Bridge privacy policy

Effective December 26, 2026 · Published by Leo Brunner

This policy covers Brunner Code Bridge, its local Codex package and the optional `codex-team` companion. The publisher operates no bridge server, analytics service or telemetry collector. The plugin does not send the publisher your code, prompts, replies, account credentials or usage records.

## What happens on your computer

- The Python helper reads the task you supply. For a requested Git review, it reads changes in the selected tracked files, including deleted lines. It compacts matching patches using a temporary local file that closes after processing. The helper does not keep a prompt or reply log.
- The helper stores project paths, conversation identifiers, chat labels, optional Desktop titles and IDs, operating mode, locks, short-lived Desktop reservations and available usage counters in `~/.local/state/claude-codex-team/`. This enables follow-ups, conflict checks, routing and usage warnings. Paths and titles can contain personal details. Use neutral chat names.
- Local status, chat listing and patch preview do not start a peer model turn. If you ask a host assistant to run them, its normal chat history and tool output handling still apply.

## When information leaves your computer

When you ask for a handoff, the destination CLI or app receives the question and selected context using the account you configured. This may include source code, file names, Git changes, project instructions, prior conversation history and personal information present in your files. The destination can inspect additional files during reviews and can change files during authorized edits. Results, tool output and errors can appear in the initiating assistant's conversation.

For explicitly requested macOS Desktop actions, Computer Use can process visible app content, including window titles, project details, draft text and replies. Close unrelated private content first. Desktop permissions may be broader than CLI permissions.

OpenAI, Anthropic and any inference providers you configure process data under your agreements and account settings. Sign in directly with the relevant provider. The bridge does not collect sign-in secrets or run its own authentication service. Choose only material you are allowed to share. Do not include passwords, API keys, payment card information, protected health information or government identifiers. The local filters cannot detect every sensitive value.

## Retention and deletion

- Local metadata has no automatic deletion schedule. It remains until overwritten, released or removed. Desktop reservations expire after 120 seconds even if an expired file remains. Failed requests may leave quarantined session references for inspection.
- To clear all bridge metadata, first end all running bridge turns. In Finder, use **Go to Folder** to open `~/.local/state/` and move only the `claude-codex-team` folder to Trash. This removes saved routing and usage history for both plugins across projects. Uninstalling the plugins alone may leave this directory behind.
- Clearing bridge metadata or starting a new chat does not delete provider conversations, local CLI history, files changed in your project or backup copies. Use the relevant provider or system controls to manage those copies. Provider retention periods depend on the account and service. See the [OpenAI privacy policy](https://openai.com/policies/privacy-policy/) and [Anthropic privacy policy](https://www.anthropic.com/legal/privacy).

## Voluntary support requests

If you post a GitHub issue, GitHub, the maintainer and the public can see your username, report and any attachments. These details are used to investigate and respond to your request. Public material remains visible until removed through GitHub's controls. Avoid personal or confidential details. Edit or remove your post where possible, or request help through [project support](SUPPORT.md). GitHub handles site and account information under its [privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement).

[Project](README.md) · [Support](SUPPORT.md) · [Terms](TERMS.md)
