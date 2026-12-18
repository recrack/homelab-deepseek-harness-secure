#!/usr/bin/env python3
"""Inventory a committed Git tree without following filesystem links or reading the worktree."""

import argparse
import csv
import gzip
import hashlib
import io
import json
import posixpath
import re
import subprocess
from collections import Counter
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

DOC = {
    ".md",
    ".mdx",
    ".mdc",
    ".markdown",
    ".rst",
    ".adoc",
    ".asciidoc",
    ".org",
    ".wiki",
    ".tex",
}
OFFICE = {".docx", ".pptx", ".pdf", ".ipynb"}
R = "restates-code-or-types"
M = "mechanically-enforceable"
J = "irreducible-judgment"
NORMATIVE = re.compile(
    r"\b(?:must|shall|should|always|never|required|forbid|reject|validate|ensure|check|assert|enforce|verify|prevent|require|exactly|cannot|disallow)\b",
    re.IGNORECASE,
)
JUDGMENT = re.compile(
    r"\b(?:prefer|appropriate|when necessary|judgment|reasonable|genuinely|meaningful|readab\w*|trade[- ]?off|rationale|concise|clearly|non[- ]trivial|unnecessary|avoid|recommend)\b",
    re.IGNORECASE,
)
SENTENCE = re.compile(
    r"(?<=[.!?;])\s+(?=[A-Za-z\u00c0-\u024f\u4e00-\u9fff`*\[<(])|(?<=[。！？；])"
)
INLINE = re.compile(
    r"`+[^`\n]+`+|\]\([^)]*\)|https?://\S+|\b(?:e\.g\.|i\.e\.|vs\.)", re.IGNORECASE
)
RULE_NAMES = {
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    ".cursorrules",
    ".windsurfrules",
    ".clinerules",
    "copilot-instructions.md",
}


def git(*args, data=None):
    return subprocess.check_output(["git", *args], input=data)


def parts(path):
    return PurePosixPath(path).parts


def fixture(path):
    return any(
        x in {"fixtures", "snapshots", "expected", "tests", "workspace.expected"}
        for x in parts(path)
    )


def classify_path(path, skill_dirs):
    p = PurePosixPath(path)
    instruction = p.name in RULE_NAMES or path.startswith(
        (".cursor/rules/", ".github/instructions/", ".claude/rules/")
    )
    skill = next(
        (directory for directory in p.parents if str(directory) in skill_dirs), None
    )
    if (
        path == "snapshots/AGENTS.md"
        or instruction
        and not (
            {"fixtures", "snapshots", "workspace", "workspace.expected"} & set(p.parts)
        )
    ):
        audience = "developer-instructions"
    elif fixture(path):
        audience = "test-input-or-oracle"
    elif path.startswith(".agents/notes/archived/"):
        audience = "frozen-history"
    elif path.startswith(".agents/notes/"):
        audience = "decision-record"
    elif path.startswith(".agents/skills/"):
        audience = "developer-skill"
    elif instruction or path == ".claude/skills":
        audience = "developer-instructions"
    elif skill:
        audience = "shipped-agent-skill"
    elif path.startswith(("docs/user/", "docs/upgrade-guide/")):
        audience = "product-user"
    elif path.startswith("vendor/"):
        audience = "third-party"
    elif p.name.upper() in {"LICENSE", "COPYING", "NOTICE"} or "licenses" in p.parts:
        audience = "legal"
    elif any(x.startswith(("system-prompt", "tool-prompt")) for x in p.parts):
        audience = "shipped-agent-prompt"
    else:
        audience = "shared-reference"
    if (
        p.suffix.lower() in DOC
        or instruction
        or p.name in {"README", "CONTRIBUTING", "CHANGELOG", "DESIGN"}
    ):
        return "text", audience
    if p.suffix.lower() == ".txt" or audience == "legal":
        return "text", audience
    if (
        skill
        or path.startswith((".archify/", "docs/"))
        or "docs" in p.parts
        or path == ".claude/skills"
        or p.suffix.lower() in OFFICE
    ):
        return "resource", audience
    return "other", ""


def corpus(rev):
    files = {}
    for record in git("ls-tree", "-rlz", rev).split(b"\0"):
        if not record:
            continue
        meta, raw_path = record.split(b"\t", 1)
        mode, kind, oid, size = meta.split()
        if kind != b"blob":
            raise ValueError(f"unsupported Git object at {raw_path!r}: {kind!r}")
        path = raw_path.decode()
        files[path] = (mode.decode(), oid.decode(), int(size))
    return files


def fragments(text):
    """Split outside Markdown code spans and link targets, keeping all source characters."""
    masked = INLINE.sub(lambda m: "x" * len(m[0]), text)
    start = 0
    for match in SENTENCE.finditer(masked):
        if text[start : match.start()].strip():
            yield text[start : match.start()].strip()
        start = match.end()
    if text[start:].strip():
        yield text[start:].strip()


def units(text):
    """Each nonempty source line has a row or belongs to a row's line range."""
    pending = []
    start = 0
    fence = ""
    frontmatter = text.startswith("---\n")

    def flush(last):
        if not pending:
            return []
        row = " ".join(pending)
        pending.clear()
        return [(start, last, "prose", claim) for claim in fragments(row)]

    lines = text.splitlines()
    for number, raw in enumerate(lines, 1):
        s = raw.strip()
        fence_start = re.match(r"^(`{3,}|~{3,})", s)
        if fence or fence_start:
            yield from flush(number - 1)
            if fence and re.fullmatch(
                re.escape(fence[0]) + "{" + str(len(fence)) + ",}", s
            ):
                fence = ""
                kind = "syntax"
            elif not fence:
                fence = fence_start[1]
                kind = "syntax"
            else:
                kind = "example"
        elif frontmatter:
            kind = "syntax" if s == "---" else "metadata"
            if s == "---" and number > 1:
                frontmatter = False
        elif not s:
            yield from flush(number - 1)
            continue
        elif re.match(r"^(?:#{1,6}\s|<!--|---+$|\[.*\]:\s)", s):
            kind = "structure"
        elif s.startswith("|"):
            kind = "structure" if re.fullmatch(r"[\s|:\-]+", s) else "table"
        else:
            if re.match(r"(?:[-*+] |\d+[.)] |>)", s):
                yield from flush(number - 1)
            if not pending:
                start = number
            pending.append(s)
            continue
        yield from flush(number - 1)
        if s:
            yield number, number, kind, s
    yield from flush(len(lines))


@contextmanager
def table(path, columns):
    with (
        path.open("wb") as output,
        gzip.GzipFile(fileobj=output, mode="wb", filename="", mtime=0) as compressed,
        io.TextIOWrapper(compressed, encoding="utf-8", newline="") as stream,
    ):
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(columns.split())
        yield writer


def blobs(oids):
    unique = sorted(set(oids))
    raw = io.BytesIO(
        git("cat-file", "--batch", data=("".join(x + "\n" for x in unique)).encode())
    )
    result = {}
    for wanted in unique:
        oid, kind, size = raw.readline().split()
        assert oid.decode() == wanted and kind == b"blob"
        result[wanted] = raw.read(int(size))
        assert raw.read(1) == b"\n"
    return result


def assess(claim, kind):
    if kind in {"syntax", "structure"} or re.fullmatch(
        r"[-*]?\s*\[[^\]]+\]\(#[^)]*\)|(?:</?(?:details|summary|a)\b[^>]*>[^<]*)+",
        claim,
    ):
        return "", "structure-indexed", ""
    if kind == "metadata" and not re.match(
        r"^(?:description|summary|when_to_use):", claim, re.IGNORECASE
    ):
        return "", "metadata-indexed", ""
    if kind == "example":
        return "", "example-indexed", ""
    if JUDGMENT.search(claim):
        return J, "unverified-judgment-hypothesis", ""
    if NORMATIVE.search(claim):
        return M, "unverified-enforcement-hypothesis", ""
    return R, "unverified-descriptive-hypothesis", ""


def generated_lines(path, text, declared):
    """Map generator-owned regions and manifest-declared examples to their source checker."""
    if not path.startswith("docs/") and path not in declared:
        return {}
    region = ""
    result = {}
    generators = {
        "config-catalog": "scripts/gen-config-catalog.ts",
        "cordis-surface": "scripts/gen-cordis-catalog.ts",
        "event-producer-consumer": "scripts/gen-doc-graphs.ts",
        "module-graph": "scripts/gen-module-graph.ts",
    }
    lines = text.splitlines()
    for index, line in enumerate(lines):
        marker = re.match(r"<!-- (BEGIN|END) GENERATED ([\w-]+)", line)
        if marker:
            region = generators.get(marker[2], "") if marker[1] == "BEGIN" else ""
        elif region:
            result[index + 1] = ("generator-owned", region)
    if path in declared:
        for match in re.finditer(
            r"^```ts (?:type-equiv|public-api)\s*\n(.*?)^```[ \t]*$",
            text,
            re.MULTILINE | re.DOTALL,
        ):
            symbol = re.search(
                r"^(?:\s*(?:export|declare|abstract)\s+)*\s*(?:interface|class|type|enum|function|const)\s+([\w$]+)",
                match[1],
                re.MULTILINE,
            )
            source = declared[path].get(symbol[1]) if symbol else None
            if source:
                first = text.count("\n", 0, match.start(1)) + 1
                for number in range(first, first + len(match[1].splitlines())):
                    result[number] = (
                        "manifest-backed-declaration",
                        source + "; scripts/verify-type-equiv.ts",
                    )
    return result


def read_reviews(path):
    if path is None:
        return {}
    result = {}
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            key = (row["path"], row["oid"], int(row["part"]))
            if key in result or row["classification"] not in {R, M, J, ""}:
                raise ValueError(f"invalid review at {key}")
            result[key] = row
    return result


def matched_declarations(revision):
    helper = Path(__file__).resolve().with_name("inventory-matches.mjs")
    output = subprocess.check_output(["node", helper, revision], text=True)
    matches = {}
    for line in output.splitlines():
        path, first, last, location, count = json.loads(line)
        for number in range(first, last + 1):
            matches[path, number] = f"{location} ({count} exact source match(es))"
    return matches


def exact_command(text, scripts):
    # The fact is the command's presence in the root manifest. Comments, arguments,
    # shell expansions and claims about effects require a separate review.
    match = re.fullmatch(
        r"(?:\$ )?pnpm(?: (?:-w|--workspace-root))? run ([A-Za-z0-9_.:-]+)", text
    )
    if match and match[1] in scripts:
        return f"package.json#/scripts/{match[1]} = {scripts[match[1]]}"
    return None


def inventory(revision, output, review_file=None):
    reviews = read_reviews(review_file)
    rev = git("rev-parse", "--verify", revision + "^{commit}").decode().strip()
    files = corpus(rev)
    matches = matched_declarations(rev)
    scripts = (
        json.loads(git("cat-file", "blob", files["package.json"][1])).get("scripts", {})
        if "package.json" in files
        else {}
    )
    active = Counter()
    declared = {}
    manifest = "scripts/type-equiv.manifest.json"
    if manifest in files:
        manifest_oid = files[manifest][1]
        for entry in json.loads(git("cat-file", "blob", manifest_oid))["entries"]:
            declared.setdefault(entry["doc"], {})[entry["symbol"]] = entry["source"]
    skills = {
        str(PurePosixPath(p).parent)
        for p in files
        if PurePosixPath(p).name == "SKILL.md"
    }
    kinds = {p: classify_path(p, skills) for p in files}
    data = blobs(
        oid
        for p, (mode, oid, _) in files.items()
        if mode == "120000" or kinds[p][0] == "text"
    )
    output.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    candidates = Counter()
    with (
        table(
            output / "tree.tsv.gz",
            "path mode oid bytes kind audience link canonical effective_bytes",
        ) as tree,
        table(
            output / "files.tsv.gz",
            "path mode oid bytes kind audience link canonical effective_bytes rows",
        ) as docs,
        table(
            output / "claims.tsv.gz",
            "path oid start_line end_line part kind classification review evidence text",
        ) as claims,
        table(
            output / "active-developer.tsv.gz",
            "path oid bytes scored reviewed mechanical_evidence unresolved descriptive_hypotheses enforcement_hypotheses judgment_hypotheses",
        ) as active_table,
    ):
        for path, (mode, oid, size) in files.items():
            kind, audience = kinds[path]
            link = data[oid].decode() if mode == "120000" else ""
            canonical = path
            seen = set()
            while canonical in files and files[canonical][0] == "120000":
                if canonical in seen:
                    raise ValueError(f"link cycle: {path}")
                seen.add(canonical)
                target = data[files[canonical][1]].decode()
                canonical = posixpath.normpath(
                    posixpath.join(posixpath.dirname(canonical), target)
                )
            effective = files[canonical][2] if canonical in files else ""
            row = [path, mode, oid, size, kind, audience, link, canonical, effective]
            tree.writerow(row)
            counts["tree-files"] += 1
            if kind == "other":
                continue
            counts["inventory-files"] += 1
            counts["inventory-bytes"] += size
            counts["audience/" + audience] += 1
            if mode == "120000":
                counts["aliases"] += 1
            seq = 0
            file_counts = Counter()
            if kind == "text" and mode != "120000":
                text = data[oid].decode("utf-8-sig")
                origins = generated_lines(path, text, declared)
                for a, b, item, claim in units(text):
                    seq += 1
                    key = (path, oid, seq)
                    if key in reviews:
                        review = reviews.pop(key)
                        if (
                            hashlib.sha256(claim.encode()).hexdigest()
                            != review["claim_sha256"]
                        ):
                            raise ValueError(f"stale review at {key}")
                        category, level, evidence = (
                            review["classification"],
                            review["review"],
                            review["evidence"],
                        )
                    elif a in origins and item in {"example", "prose", "table"}:
                        category = R
                        level, evidence = origins[a]
                    elif item == "example" and (path, a) in matches:
                        category, level, evidence = (
                            R,
                            "exact-source-declaration",
                            matches[path, a],
                        )
                    elif item == "example" and (
                        command := exact_command(claim, scripts)
                    ):
                        category, level, evidence = R, "exact-root-command", command
                    else:
                        category, level, evidence = assess(claim, item)
                    if category:
                        file_counts["scored"] += 1
                        if level.startswith("unverified-"):
                            file_counts["unresolved"] += 1
                            file_counts[category] += 1
                        elif level.startswith("reviewed-"):
                            file_counts["reviewed"] += 1
                        else:
                            file_counts["mechanical_evidence"] += 1
                    claims.writerow(
                        [path, oid, a, b, seq, item, category, level, evidence, claim]
                    )
                    counts["rows/" + level] += 1
                    if category:
                        candidates[category] += 1
            docs.writerow(row + [seq])
            if audience in {"developer-instructions", "developer-skill"}:
                active.update(file_counts)
                active_table.writerow(
                    [
                        path,
                        oid,
                        size,
                        *[
                            file_counts[key]
                            for key in (
                                "scored",
                                "reviewed",
                                "mechanical_evidence",
                                "unresolved",
                                R,
                                M,
                                J,
                            )
                        ],
                    ]
                )
    if reviews:
        raise ValueError(f"{len(reviews)} reviews outside supplied tree")
    summary = {
        "revision": rev,
        "active_developer_only": dict(sorted(active.items())),
        "scope": "tracked immutable blobs; symlink rows reference target; directory aliases have no effective byte count",
        "counts": dict(sorted(counts.items())),
        "classification_hypotheses_and_reviewed": dict(sorted(candidates.items())),
        "developer_skill_entries": sum(x.startswith(".agents/skills/") for x in skills),
        "all_skill_entries": len(skills),
        "cursor_rule_paths": sorted(
            p
            for p in files
            if p.startswith(".cursor/rules/") or PurePosixPath(p).name == ".cursorrules"
        ),
    }
    (output / "inventory-summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("revision", help="Git commit or ref")
    cli.add_argument("output", type=Path)
    cli.add_argument(
        "--reviews",
        type=Path,
        help="Optional blob- and claim-digest-pinned manual review TSV",
    )
    args = cli.parse_args()
    inventory(args.revision, args.output, args.reviews)
