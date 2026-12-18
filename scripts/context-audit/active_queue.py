"""Route active claims to review or executable probes from the inventoried Git tree."""

import argparse
import bisect
import collections
import csv
import gzip
import io
import json
import os
import posixpath
import re
import subprocess
from pathlib import Path


def tsv(folder, name):
    with gzip.open(folder / (name + ".tsv.gz"), "rt", newline="") as handle:
        yield from csv.DictReader(handle, delimiter="\t")


def key_for(path, families):
    if path.startswith(".agents/skills/"):
        return path.split("/")[2]
    return next(
        k
        for k in sorted(families, key=len, reverse=True)
        if path == k or path.startswith(k + "/")
    )


def family_route(routes, key, path, section, text):
    for title, pattern, owner, probe in routes["topics"]:
        if re.search(pattern, text, flags=re.IGNORECASE):
            return "text-topic-proposal", title, owner, probe
    for family, pattern, title, owner, probe in routes["sections"]:
        if key == family and re.search(
            pattern, section + " " + os.path.basename(path), flags=re.IGNORECASE
        ):
            return "section-proposal", title, owner, probe
    title, owner, probe = routes["families"][key]
    return "file-scope-proposal", title, owner, probe


def references(path, text, files, scripts):
    supported = []
    unknown = []
    # Verify targets separately. A valid target does not validate an assertion
    # about behavior, a fragment, runtime availability or successful execution.
    for match in re.finditer(r"\[[^\]]*\]\(([^\s()]+)\)", text):
        target = match[1]
        if ":" in target or target.startswith("#"):
            continue
        target = target.split("#")[0]
        candidates = [
            posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
        ]
        if target.startswith("/"):
            candidates = [target.lstrip("/")]
        for candidate in candidates:
            if candidate in files:
                supported.append("tracked:" + candidate)
    for label in re.findall(r"\bpnpm run ([\w:-]+)", text):
        (supported if label in scripts else unknown).append("package-script:" + label)
    return "; ".join(dict.fromkeys(supported)), "; ".join(dict.fromkeys(unknown))


def main(folder):
    routes = json.loads((folder / "verification" / "active-routing.json").read_text())
    summary = json.loads((folder / "inventory-summary.json").read_text())
    rev = summary["revision"]
    active = {r["path"] for r in tsv(folder, "active-developer")}
    files = set(
        subprocess.check_output(["git", "ls-tree", "-r", "--name-only", "-z", rev])
        .decode()
        .rstrip("\0")
        .split("\0")
    )
    scripts = json.loads(
        subprocess.check_output(["git", "show", rev + ":package.json"])
    )["scripts"]
    owners = {v[1] for v in routes["families"].values()} | {
        r[-2] for r in routes["topics"] + routes["sections"]
    }
    for owner in owners:
        assert owner in files or (
            owner.endswith("/") and any(p.startswith(owner) for p in files)
        ), owner
    headings = collections.defaultdict(list)
    exact = collections.defaultdict(list)
    rows = []
    for r in tsv(folder, "claims"):
        p = r["path"]
        if p not in active:
            continue
        if r["kind"] == "structure" and (m := re.match(r"^#{1,6}\s+(.+)", r["text"])):
            headings[p].append((int(r["start_line"]), m[1]))
        if r["classification"]:
            rows.append(r)
            s = r["text"]
            if len(s) >= 50:
                exact[s].append((p, r["start_line"], r["part"]))
    counts = collections.Counter()
    groups = collections.Counter()
    owners_used = collections.Counter()
    duplicates = set()
    examples = {}
    fields = [
        "path",
        "start_line",
        "end_line",
        "part",
        "section",
        "text",
        "classification",
        "initial_status",
        "evidence",
        "route",
        "topic",
        "proposed_owner",
        "falsification",
        "status",
        "disposition",
        "equal_active_text",
        "verified_subfacts",
        "unverified_script_tokens",
    ]
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fields, dialect="excel-tab", lineterminator="\n")
    writer.writeheader()
    for r in rows:
        p, line = r["path"], int(r["start_line"])
        h = headings[p]
        i = bisect.bisect_right(h, (line, chr(0x10FFFF))) - 1
        section = h[i][1] if i >= 0 else ""
        route, topic, owner, probe = family_route(
            routes, key_for(p, routes["families"]), p, section, r["text"]
        )
        level = r["review"]
        if level.startswith("unverified"):
            status = "proposal only"
            disposition = "Compare supported and violating cases against owner; redact only the covered assertion after gate integration."
            if r["classification"] == "irreducible-judgment":
                disposition = "Use the claim as a blinded evaluation candidate; preserve until evidence covers its applicable task."
            elif r["classification"] == "restates-code-or-types":
                disposition = "Check this proposition and its exceptions against implementation at the proposed owner before editing."
        elif level == "reviewed-judgment":
            status, disposition = (
                "reviewed judgment",
                "Evaluate on a representative task; cite the recorded rationale.",
            )
        elif level == "reviewed-proposed-check":
            status, disposition = (
                "reviewed, test pending",
                "Implement the recorded proposal with good and bad controls before removing text.",
            )
        elif level == "reviewed-mismatch":
            status, disposition = (
                "contradiction",
                "Reconcile the claim with the evidence before relying on it.",
            )
        else:
            status, disposition = (
                "evidence recorded",
                "Inspect recorded evidence and preserve any audience-specific context before removing duplicate text.",
            )
        sibs = [(q, n, i) for q, n, i in exact.get(r["text"], []) if q != p]
        if sibs:
            duplicates.add(r["text"])
        same = "; ".join(f"{q}:{n}#{i}" for q, n, i in sibs)
        facts, unknown = references(p, r["text"], files, scripts)
        counts[route] += 1
        counts[status] += 1
        counts["with_exact_other_active_file"] += bool(same)
        counts["with_checked_subfact"] += bool(facts)
        counts["with_unresolved_script_token"] += bool(unknown)
        if level.startswith("unverified"):
            counts["previously_unresolved/" + route] += 1
            counts["previously_unresolved/with_checked_subfact"] += bool(facts)
            counts["previously_unresolved/with_exact_other_active_file"] += bool(same)
        groups[topic] += 1
        owners_used[owner] += 1
        writer.writerow(
            {
                **{
                    k: r[k]
                    for k in (
                        "path",
                        "start_line",
                        "end_line",
                        "part",
                        "text",
                        "classification",
                        "evidence",
                    )
                },
                "initial_status": level,
                "section": section,
                "route": route,
                "topic": topic,
                "proposed_owner": owner,
                "falsification": probe,
                "status": status,
                "disposition": disposition,
                "equal_active_text": same,
                "verified_subfacts": facts,
                "unverified_script_tokens": unknown,
            }
        )
        examples.setdefault(topic, f"{p}:{line} — {r['text']}")
    assert len(rows) == summary["active_developer_only"]["scored"]
    data = out.getvalue().encode()
    (folder / "active-claim-queue.tsv.gz").write_bytes(gzip.compress(data, mtime=0))
    (folder / "active-queue-summary.json").write_text(
        json.dumps(
            {
                "rev": rev,
                "units": len(rows),
                "definition": "A listed owner identifies a review target, not proof of enforcement. Subfacts verify only literal tracked targets and root script existence. Equal text requires exact content in different active files and at least 50 characters; contexts can differ.",
                "routes_and_status": dict(counts),
                "unique_repeated_texts": len(duplicates),
                "groups": dict(groups.most_common()),
                "owners": dict(owners_used.most_common()),
                "examples": examples,
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    main(parser.parse_args().folder)
