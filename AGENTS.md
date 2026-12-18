# DeepSeek Harness

## Conventions

Homelab offline plugins use the [integration skill](https://github.com/recrack/homelab-dsh-plugins/blob/master/.agents/skills/homelab-dsh-plugin-integration/SKILL.md).

Consult the [architecture](docs/architecture.md) when changing boot, plugin composition, or shared services. Choose a documented plugin extension point for new behavior. Changes to the agent loop also update the architecture. Before changing public interfaces, client state, sessions, remote services, or resource lifecycles, consult the relevant [defensive patterns](docs/defensive-patterns/README.md).

- Keep public API consumers in sync. For durable data, check [release status](docs/session-format-status.md) and [persistence review](docs/cookbook/reviewing-persistence-type-changes.md). Add a new generation for an adjacent migration. Readers must safely distinguish same-version changes. Predecessors alone do not imply fallback or downgrade support.
- Make model-visible inputs reconstructable from session events. [Session projections](.agents/skills/dsh-session-projection/SKILL.md) own derived state.
- A [capability](docs/glossary.md#capability-seam) needs a definition, provider, and consumer. Attach registrations to the owning effect and verify disposal. Validate data at its parser, process, storage, or wire boundary. At typed internal calls, trust the interface.
- Make deployment choices explicit in validated plugin configuration. Put defaults in the owning resolver. Fail as soon as invalid configuration can be established. For recoverable errors, specify containment and how callers learn the outcome. See [error handling](.agents/skills/dsh-error-handling/SKILL.md).
- Agree on each tool's UI presentation when designing its events. Use the [UI review](.agents/skills/dsh-client-ui-ux/SKILL.md) for visible changes. Obtain design approval for new [official plugin glyphs](.agents/skills/dsh-official-plugin-artwork/SKILL.md).
- Update affected README and JSDoc when behavior changes. Describe ownership, failures, and compatibility. Follow [documentation guidance](docs/AGENTS.md) and record externally perceptible breaks in an [upgrade guide](.agents/skills/dsh-create-upgrade-guide/SKILL.md). Reserve [Agent Notes](.agents/notes/README.md) for durable decisions.
- Follow the [vendor sync procedure](vendor/README.md) when changing pinned sources. Consult the [signing guide](apps/desktop/windows-signing/README.md) before packaging Windows builds. Keep credentials private and live-provider tests opt-in.

## Commands

Use [package scripts](package.json) and the [gate registry](scripts/run-gates.ts) to select checks. If a host sandbox blocks a required command, retry it unchanged with the narrowest host escalation. Establish that the failure came from the sandbox first.

### Run relevant checks locally

- Exercise the changed behavior through its normal entry point. Nontrivial user-visible or model-visible changes need keyless [snapshot coverage](docs/testing.md#when-a-snapshot-test-is-required). A change to session lifecycle, the agent loop, or event envelopes also needs evidence from both SDKs.
- Test Web flows with the [in-page directory picker overlay](apps/web/tests/pin-browse-picker.overlay.yml) unless testing the native picker. Validate consumer types after the latest artifacts build, or run `pnpm run build`.
- Wire mechanically checkable invariants into an executed gate. Exercise rejection as well as acceptance. Keep exceptions narrow.
- Before pushing or after publishing a rewritten stack, run the [applicable checks](.agents/skills/dsh-pre-push-checks/SKILL.md). Split independent changes. Recheck the remote before rewriting and use `--force-with-lease`. Follow the [PR guidance](.agents/skills/dsh-pr-description/SKILL.md) and report the commands actually run.
