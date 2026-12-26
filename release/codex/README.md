# Brunner Code Bridge · Codex store candidate

This folder contains the public listing and icons for the desktop plugin. The ZIP is built from these files and the existing [Codex-side runtime](../../plugins/claude-code-gui/skills). This is a release candidate. Store eligibility and publication are unconfirmed.

## Release 0.3.1

- Send scoped Git patches directly to a named CLI conversation. Identical hunks with matching object IDs and modes appear once, with all affected paths listed.
- Choose low effort for simple questions and see a warning when reported input crosses the configured threshold.
- Keep parallel reviews running while checking local status. CLI edits sharing a project root remain exclusive.
- Check and renew the Desktop reservation against the visible chat ID before sending.

The public identifier is `brunner-code-bridge`. The existing local marketplace still uses `claude-code-gui`. Its identifier also appears in the fixed sender label so the receiver can distinguish relayed messages. The public ZIP uses the same skill text and Python helper as the local plugin. The optional [Claude-side companion](../../plugins/codex-team) is installed separately.

## Build and verify

Run from the repository root with Python 3.9 or later.

```sh
python3 -B -m unittest discover -s tests -v
python3 -B tools/build_store.py
cd dist/codex
shasum -a 256 -c brunner-code-bridge-0.3.1.zip.sha256
unzip -l brunner-code-bridge-0.3.1.zip
```

The build only includes the portable manifest, two PNG files, two skills, the shared Python helper and the license. It checks metadata and assets, rejects symbolic links, reopens the ZIP and compares its contents with the source. It uses no account, token or network connection.

The ZIP is for the skills-only, desktop execution path. It contains no app binding or MCP server. The helper uses the user's installed CLI or, with explicit permission, the visible macOS app. The ZIP does not include credentials or either provider's software.

## Review checklist

1. Confirm eligibility for the third-party integration with both providers before submitting. Read [OpenAI's plugin guidelines](https://developers.openai.com/plugins/plugin-guidelines) and [Anthropic's Claude Code guidance](https://code.claude.com/docs/en/legal-and-compliance). The publisher is independent.
2. Open the [project](https://github.com/BrunnerLeo/claude-gui-bridge), [support](../../SUPPORT.md), [privacy](../../PRIVACY.md) and [terms](../../TERMS.md) pages without signing in. Check that they still reflect the packaged behavior.
3. Use a clean local marketplace to test the extracted ZIP. Verify the name and icons, both enabled skills, local status and a scoped patch preview. Use only disposable test data for provider requests.
4. After receiving authorization to proceed, follow the [desktop submission instructions](https://developers.openai.com/plugins/deploy/desktop-only). Check the verified publisher, worldwide availability, skill scans, listing and required attestations in the developer portal. Only the publisher can make those attestations. Upload, review and publication are separate actions.

[Installation and usage](../../README.md)
