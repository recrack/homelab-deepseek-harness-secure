# Agent context audit

The experiment asked a coding model to repair byte ownership in `TextRetainer`. A producer could overwrite
retained output by reusing a Node Buffer after `push`. A small retained view could also pin a large backing
allocation. The experiment used the original repository commit for all code and tests.

| Instructions available | Initial instruction bytes | Primary scores / 10 | Primary median | With source and tests supplied / 10 | Second median |
| --- | ---: | --- | ---: | --- | ---: |
| Full root, package rules, skill catalog and documents | 34,079 | 2, 2, 9 | 2 | 2, 2, 2 | 2 |
| Minimal root, two package rules and the optional package README | 541 | 2, 2, 8 | 2 | 10, 2, 3 | 3 |
| Minimal root alone | 64 | 2, 2, 2 | 2 | 7, 8, 10 | 8 |

Each column uses three fresh seed-matched workers per condition. Starting with minimal text, the domain bundle
had to improve the median by two points to replace it. Full text then had to clear the same margin. Both
cohorts selected the minimal root for this task. The 64 bytes contain one instruction; they exclude the
common task, tool protocol and any source supplied equally to all workers.

All primary runs reached their 24-request ceiling. Six returned empty patches. A separate preregistration
supplied the source and test file up front and constrained tool arguments. It changed both factors together.
Full-context workers spent this second cohort searching and reading. All three minimal-context workers edited
the implementation. Different adapters, a single task and three seeds limit broader conclusions.

The full condition exposed catalog entries for 22 skills. No worker requested a skill body. One Markdown
document supplied tool-result text in the first cohort and four did in the second. The evidence distinguishes
listed filenames, full documents injected by the loader, skill descriptions, explicit reads and grep matches.

## Reproduce or inspect a run

Use the evidence bundle with the baseline revision named in its frozen `control/preregister.json`. It includes
the two manifests, exact drivers, adapter sentinel, text-only Git commits, all transcripts, submitted diffs,
compiled artifacts, probe results, masked judgments and per-file exposure tables. Invalidated collection
attempts have separate manifests. The provided Git bundle requires the original baseline commit.

1. From a checkout containing the baseline, run `inventory.py REV OUTPUT --reviews REVIEWS.tsv`.
   The archive contains the digest-pinned review data, verified generated/source matches and control scripts.
   Use `active_queue.py OUTPUT` with its routing data under `OUTPUT/verification` to reproduce the action queue.
2. Use `trials.py prepare`, then `trials.py run`, with the same `--out`, `--preregister` and `--sha256`.
   Select `--sensitivity` for the second protocol. The endpoint must serve the model in the manifest.
   The preserved transcripts also support verification without a model call.
3. Run `verify_trials.py --out DIR --preregister FILE` for each batch, adding `--sensitivity` for the second.
   It reconstructs each request and accepted tool result from the commit and edits, then reproduces the diff.
4. `grade.py SUBMISSION BASELINE_TS --image LOCAL_NODE_IMAGE` compiles with the installed TypeScript and runs
   eight probes in a network-disabled container. A separate judge receives anonymized diffs and builds.
   `decision.py BATCH JUDGMENTS PACKET_MAP` verifies packet hashes and applies the registered decision rule.

A post-score check ran each distinct submission's own Vitest suite. Six of nine distinct patches or baselines
had test failures, including both 10/10 submissions. The fixed rubric scored the requested regression
assertion and stress probes; it missed unrelated broken assertions. Use `submission_suite.py SOURCE TESTS
--image LOCAL_NODE_IMAGE` to detect this before accepting a change. This check did not change the scores.

## Reading the inventory

`tree.tsv.gz` enumerates all 17,178 baseline blobs. `files.tsv.gz` lists the 3,384 scoped resources with sizes,
including generated catalogs, tests, aliases, shipped content and frozen history. `claims.tsv.gz` preserves
original text, line ranges, classification and evidence status. Metadata, examples and structure have
separate records. The three claim classes are descriptive restatements, enforceable requirements and
judgment. A proposed classification alone cannot support deletion.

There are 194,183 substantive units. Of these, 497 received semantic review, 20,558 matched direct source or
generator evidence and 173,128 remain unverified classifications. The narrower `active-claim-queue.tsv.gz`
covers all 4,213 developer-instruction and skill units. It names the candidate owner, a falsifying case and
a disposition for each. It flags 3,912 for further review. The human manuals and historical records serve
other readers, and this experiment did not measure each skill or instruction independently.
