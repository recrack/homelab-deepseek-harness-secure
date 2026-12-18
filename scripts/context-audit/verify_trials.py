"""Verify recorded trial inputs and replay their tool actions against clean Git blobs.

Write results only after grading to keep the condition map away from the judge.
"""

import argparse
import collections
import csv
import difflib
import gzip
import json
from pathlib import Path

from trials import (
    EDITABLE,
    MODEL,
    PKG,
    ROOT,
    TARGET,
    TEST,
    Workspace,
    editable_text,
    fixture,
    initial,
    parse_actions,
    prose,
    response_format,
    tree,
    write_json,
)


def verify_tree_delta(base, current):
    for name in set(base) | set(current):
        if base.get(name) != current.get(name):
            assert name in base and base[name][0] == "100644", name
            # This independent allowlist catches helper programs or symlinks
            # removed by an overbroad instruction-directory classifier.
            assert name.endswith((".md", ".mdc", ".mdx", ".rst", ".adoc")), name
            assert not fixture(name), name


def audit(out, lock, sensitivity=False):
    private, repo, results = out / "private", out / "repo.git", out / "results"
    jobs = json.loads((private / "assignments.json").read_text())
    revisions = json.loads((private / "conditions.json").read_text())
    assert len({j["id"] for j in jobs}) == len(jobs) == 9
    for block in range(3):
        batch = jobs[3 * block : 3 * block + 3]
        assert {j["condition"] for j in batch} == set("ABC")
        assert {j["seed"] for j in batch} == {lock["seeds"][block]}
    base = tree(repo, lock["baseline"])
    for rev in revisions.values():
        current = tree(repo, rev)
        verify_tree_delta(base, current)
    per_path = collections.defaultdict(lambda: collections.defaultdict(set))
    summaries = []
    for j in jobs:
        ident = j["id"]
        box = Workspace(repo, revisions[j["condition"]])
        context = box.injected()
        if j["condition"] == "C":
            assert context == [("AGENTS.md", "full", ROOT)]
            assert {p for p in box.visible if prose(p)} == {"AGENTS.md"}
        elif j["condition"] == "B":
            assert {p for p in box.visible if prose(p)} == {
                "AGENTS.md",
                "packages/AGENTS.md",
                PKG + "README.md",
            }
        mode_paths = collections.defaultdict(set)
        for path, mode, _ in context:
            mode_paths[mode].add(path)
        _, messages = initial(box, sensitivity)
        if sensitivity:
            mode_paths["task_input"].update(EDITABLE)
        format_setting = response_format() if sensitivity else None
        rows = [
            json.loads(line)
            for line in (private / ident / "transcript.jsonl").read_text().splitlines()
        ]
        assert rows[0]["kind"] == "context" and rows[0]["messages"] == messages
        assert rows[-1]["kind"] == "end"
        errors = 0
        req = 0
        format_errors = 0
        accepted_calls = 0
        tokens = collections.Counter()
        finishes = collections.Counter()
        transfer = collections.Counter()
        for row in rows[1:]:
            kind = row["kind"]
            if kind == "request":
                p = row["body"]
                expected = {
                    "model": MODEL,
                    "messages": messages,
                    "temperature": 0.6,
                    "seed": j["seed"],
                    "max_tokens": 2800,
                    "reasoning_effort": "none",
                    "stream": False,
                }
                if format_setting:
                    expected["response_format"] = format_setting
                assert p == expected, (ident, row["turn"], "unexpected model context")
                req += 1
            elif kind == "format_fallback":
                assert format_setting["type"] == "json_schema" and sensitivity
                format_setting = {"type": "json_object"}
                assert (
                    row["body"]["messages"] == messages
                    and row["body"]["response_format"] == format_setting
                )
            elif kind == "response":
                b = row["body"]
                assert b["model"] == MODEL
                tokens.update(
                    {k: b["usage"][k] for k in ("prompt_tokens", "completion_tokens")}
                )
                tokens["cached_prompt_tokens"] += (
                    b["usage"].get("prompt_tokens_details", {}).get("cached_tokens", 0)
                )
                c = b["choices"][0]
                finishes[c["finish_reason"]] += 1
                assistant = c["message"].get("content") or ""
                messages.append({"role": "assistant", "content": assistant})
            elif kind == "tool_results":
                try:
                    actions = parse_actions(c["message"], sensitivity)
                    if not isinstance(actions, list) or not 1 <= len(actions) <= 12:
                        raise ValueError
                    replay = []
                    for action in actions:
                        try:
                            item = box.call(action)
                        except (KeyError, TypeError, UnicodeError, ValueError) as exc:
                            item = {"error": str(exc)}
                        replay.append(item)
                        if item.get("op") == "finish":
                            break
                except (ValueError, KeyError, TypeError):
                    replay = [
                        {
                            "error": "Reply in the required JSON object format with an actions array."
                        }
                    ]
                    format_errors += 1
                assert row["items"] == replay, (ident, row["turn"], "replay differs")
                for item in row["items"]:
                    op = item.get("op")
                    if "error" in item:
                        errors += 1
                    else:
                        accepted_calls += 1
                    for path in item.get("opened", []):
                        mode_paths[op].add(path)
                    for path in item.get("discovered", []):
                        mode_paths["listed"].add(path)
                    if op in ("read", "grep"):
                        transfer[op] += len(
                            json.dumps(item["output"], ensure_ascii=False).encode()
                        )
                if not any(i.get("op") == "finish" for i in replay):
                    messages.append(
                        {
                            "role": "user",
                            "content": json.dumps(replay, ensure_ascii=False),
                        }
                    )
        for mode, paths in mode_paths.items():
            for p in paths:
                per_path[p][mode].add(ident)
        assert req <= 24
        blind = out / "blind" / ident
        assert (blind / "index.ts").read_text() == box.read(TARGET)
        assert (private / ident / "submitted.spec.ts").read_text() == box.read(TEST)
        patch = "".join(
            line
            for p in EDITABLE
            for line in difflib.unified_diff(
                editable_text(repo, box.entries, p).splitlines(keepends=True),
                box.read(p).splitlines(keepends=True),
                "a/" + p,
                "b/" + p,
            )
        )
        assert (blind / "candidate.diff").read_text() == patch
        summaries.append(
            {
                "id": ident,
                "condition": j["condition"],
                "seed": j["seed"],
                "requests": req,
                "end": rows[-1]["status"],
                "source_changed": box.read(TARGET)
                != editable_text(repo, box.entries, TARGET),
                "test_changed": box.read(TEST)
                != editable_text(repo, box.entries, TEST),
                "format_errors": format_errors,
                "tool_errors": errors,
                "accepted_calls": accepted_calls,
                "finish_reasons": finishes,
                "usage": tokens,
                "returned_json_bytes": transfer,
                "injected_bytes": sum(len(s.encode()) for _, _, s in context),
                "exposure": {k: sorted(v) for k, v in mode_paths.items()},
            }
        )
    results.mkdir(exist_ok=True)
    write_json(results / "verified-trials.json", summaries)
    with gzip.open(results / "document-exposures.tsv.gz", "wt", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(
            [
                "path",
                "available_A",
                "available_B",
                "available_C",
                "full_injected",
                "catalog_injected",
                "listed",
                "read",
                "grep",
            ]
        )
        visible = {k: Workspace(repo, rev).visible for k, rev in revisions.items()}
        for p in sorted(n for n in base if prose(n)):
            w.writerow(
                [
                    p,
                    *[int(p in visible[k]) for k in "ABC"],
                    *[
                        ",".join(sorted(per_path[p][mode]))
                        for mode in ("full", "catalog", "listed", "read", "grep")
                    ],
                ]
            )
    return summaries


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--out", type=Path, default=Path("/tmp/dsh-context-audit"))
    a.add_argument("--preregister", type=Path, required=True)
    a.add_argument("--sensitivity", action="store_true")
    args = a.parse_args()
    for r in audit(
        args.out, json.loads(args.preregister.read_text()), args.sensitivity
    ):
        print(
            r["id"],
            r["condition"],
            r["seed"],
            r["end"],
            r["format_errors"],
            r["source_changed"],
            r["test_changed"],
        )
