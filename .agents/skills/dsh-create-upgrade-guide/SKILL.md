---
name: dsh-create-upgrade-guide
description: Use when a deepseek-harness change breaks an externally perceptible surface (CLI, profiles, cordis.yml or settings keys, persisted user data, SDK or wire APIs, published package entry points), or when changing a surface that an unreleased upgrade guide already covers, to write or update docs/upgrade-guide/v<version>/<item>/guide.md.
---

# DSH Create Upgrade Guide

An upgrade guide tells a reader who runs release vT what to change to run the next release. Write it in the change that introduces the break, as soon as the break is recognized; do not defer it to release preparation.

## Scope

Write a guide only for breaks that someone outside the repository can observe after upgrading:

- `dsh` commands, flags, and profile names;
- `cordis.yml`, patch, overlay, and settings keys or their accepted values;
- persisted user data: Session logs, SQLite stores, and user data directories;
- TypeScript and Python SDK exports, JSON-RPC, HTTP, and ACP messages;
- published package names and entry points.

Pre-stable internal APIs whose consumers are all updated in the same change need no guide. A Session-format change still follows [type acknowledgements](../../../docs/cookbook/reviewing-persistence-type-changes.md); its guide states only the reader's actions and links that record.

## Write the migration

Start with the [guide template](../dsh-doc-writing/templates/upgrade-guide.md). Identify the affected reader, the old and new behavior, the exact files or commands to change, and how to verify success. Put repeatable migration work in a script.

Keep the unreleased guide current as its surface changes. Remove it if the change is reverted. Preserve previously released instructions so readers can follow one release at a time.

Run `pnpm run verify-upgrade-guides` for structure and `pnpm run verify-md-links` for links. The [pre-merge check](../../../scripts/verify-upgrade-guides.ts) compares newly added guides with the release line.
