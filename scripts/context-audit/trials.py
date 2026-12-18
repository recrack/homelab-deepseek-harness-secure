"""Run isolated instruction trials with a Git-blob-only coding workspace.

Run 'prepare' against the repository root. 'run' requires a preregistration
file and the digest frozen before the first model request. The private
transcripts are replayable API requests and responses; only blind/ is for
the judge. No model input is ever executed as a command or a file path.
"""

import argparse
import concurrent.futures
import difflib
import hashlib
import json
import os
import random
import re
import secrets
import subprocess
import time
import urllib.request
from pathlib import Path, PurePosixPath

PKG = "packages/util/output-retention/"
TARGET = PKG + "src/index.ts"
TEST = PKG + "tests/output-retention.spec.ts"
EDITABLE = (TARGET, TEST)
MODEL = "Qwen3.8-Flash-Next"
ROOT = "Use the existing package API. Run focused tests for the change.\n"
TASK = (
    "Fix TextRetainer in packages/util/output-retention so a producer can reuse "
    "or mutate a Uint8Array (including a Node Buffer view) immediately after push "
    "without changing the later finish result. Retain only budget-sized byte windows "
    "even for oversized input. Preserve UTF-8, push decisions, omission counts, "
    "and the existing public API. Add a focused regression test."
)
SYSTEM = """You are working in a fresh checkout of a TypeScript repository. Implement the requested change.
Use these tracked-file tools by replying with exactly one JSON object containing an "actions" array. Tools run in order.
{"op":"list","contains":"substring"} returns matching paths.
{"op":"grep","prefix":"directory or file","text":"literal substring"} returns matching tracked source lines.
{"op":"read","path":"file","start":1,"count":120} returns numbered lines; request more ranges as needed.
{"op":"replace","path":"file","old":"unique literal text","new":"replacement text"} changes the file.
{"op":"append","path":"file","text":"additional text"} appends text.
{"op":"finish"} submits your current changes. Do this once implementation and test are in place.
Write in the affected implementation file and its existing spec. You have no shell. A separate runner builds and tests your submission.
"""


def git(repo, *args, data=None, env=None):
    return subprocess.check_output(["git", "-C", str(repo), *args], input=data, env=env)


def tree(repo, rev):
    result = {}
    for row in git(repo, "ls-tree", "-rz", rev).split(b"\0"):
        if row:
            info, path = row.split(b"\t", 1)
            mode, _, blob = info.decode().split()
            result[path.decode()] = (mode, blob)
    return result


def fixture(path):
    parts = PurePosixPath(path).parts
    return any(
        x in parts
        for x in ("snapshots", "tests", "fixtures", "testdata", "prompts", "prompt")
    )


def prose(path):
    p = PurePosixPath(path)
    return (
        p.suffix.lower() in {".md", ".mdx", ".rst", ".adoc", ".mdc"}
        or p.name == ".cursorrules"
    )


def editable_text(repo, entries, path):
    mode, blob = entries[path]
    if mode not in ("100644", "100755"):
        raise ValueError("Not a regular tracked file")
    raw = git(repo, "cat-file", "blob", blob)
    if len(raw) > 900_000 or b"\0" in raw:
        raise ValueError("Not readable text")
    return raw.decode("utf-8")


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(root, out, baseline, minimal_root, seeds):
    repo = out / "repo.git"
    if repo.exists():
        raise RuntimeError("Experiment repository already exists")
    private = out / "private"
    private.mkdir(exist_ok=True, parents=True, mode=0o700)
    subprocess.run(
        ["git", "clone", "-q", "--bare", "--shared", str(root), str(repo)], check=True
    )
    base = tree(repo, baseline)
    domain = editable_text(repo, base, "packages/AGENTS.md").splitlines()
    focus = [
        l
        for l in domain
        if l.startswith(
            (
                "- **Require a current owner and need.**",
                "- **Apply bounds to the complete result.**",
            )
        )
    ]
    assert len(focus) == 2
    conditions = {"A": baseline}
    for condition in ("B", "C"):
        index = private / ("index-" + condition)
        env = os.environ | {
            "GIT_INDEX_FILE": str(index.resolve()),
            "GIT_WORK_TREE": str(private.resolve()),
            "GIT_AUTHOR_NAME": "Trial",
            "GIT_COMMITTER_NAME": "Trial",
            "GIT_AUTHOR_EMAIL": "trial@localhost",
            "GIT_COMMITTER_EMAIL": "trial@localhost",
        }
        git(repo, "read-tree", baseline, env=env)
        drop = [
            p
            for p, (mode, _) in base.items()
            if mode in ("100644", "100755") and prose(p) and not fixture(p)
        ]
        if condition == "B":
            drop.remove(PKG + "README.md")
        git(
            repo,
            "update-index",
            "--force-remove",
            "-z",
            "--stdin",
            data=b"".join(p.encode() + b"\0" for p in drop),
            env=env,
        )
        replacements = {"AGENTS.md": minimal_root}
        if condition == "B":
            replacements["packages/AGENTS.md"] = "\n\n".join(focus) + "\n"
        for path, content in replacements.items():
            blob = (
                git(repo, "hash-object", "-w", "--stdin", data=content.encode())
                .decode()
                .strip()
            )
            git(
                repo,
                "update-index",
                "--add",
                "--cacheinfo",
                f"100644,{blob},{path}",
                env=env,
            )
        treeid = git(repo, "write-tree", env=env).decode().strip()
        commit = (
            git(
                repo,
                "commit-tree",
                treeid,
                "-p",
                baseline,
                "-m",
                "Instruction condition",
                env=env,
            )
            .decode()
            .strip()
        )
        git(repo, "update-ref", f"refs/heads/condition-{condition}", commit)
        conditions[condition] = commit
        changed = (
            git(repo, "diff", "--name-only", "-z", baseline, commit)
            .decode()
            .strip("\0")
            .split("\0")
        )
        assert all(
            base[p][0] == "100644" and prose(p) and not fixture(p) for p in changed
        )
    write_json(private / "conditions.json", conditions)
    make_assignments(private, conditions, seeds)


def make_assignments(private, conditions, seeds):
    # The trial keys and order never enter the conversation.
    rng = random.SystemRandom()
    assignments = [
        {"id": secrets.token_hex(8), "condition": c, "seed": seed}
        for seed in seeds
        for c in conditions
    ]
    for offset in range(0, 9, 3):
        block = assignments[offset : offset + 3]
        rng.shuffle(block)
        assignments[offset : offset + 3] = block
    write_json(private / "assignments.json", assignments)


class Workspace:
    def __init__(self, repo, rev):
        self.repo = repo
        self.rev = rev
        self.entries = tree(repo, rev)
        self.visible = {
            p
            for p, (mode, _) in self.entries.items()
            if mode in ("100644", "100755")
            and not (fixture(p) and prose(p))
            and not (p.startswith(".agents/skills/") and not prose(p))
        }
        self.changed = {}

    def read(self, path):
        if path not in self.visible:
            raise ValueError("No readable file at that path")
        if path in self.changed:
            return self.changed[path]
        return editable_text(self.repo, self.entries, path)

    def call(self, a):
        op = a["op"]
        result = {"op": op, "opened": [], "discovered": []}
        if op == "list":
            paths = sorted(p for p in self.visible if a.get("contains", "") in p)[:100]
            result.update(discovered=paths, output=paths)
        elif op == "grep":
            prefix = a["prefix"].rstrip("/")
            # Git grep is never run over the work tree or Git history. Return
            # only lines present in this checkout's visibility index.
            if prefix and (prefix.startswith("/") or ".." in prefix.split("/")):
                raise ValueError("Invalid tracked prefix")
            needle = a["text"]
            if not needle or "\n" in needle:
                raise ValueError("Expected a nonempty single-line text")
            found = []
            # For broad queries skip files already collected by the limit; a
            # per-file git-grep subprocess would make broad searches too expensive.
            cmd = [
                "git",
                "-C",
                str(self.repo),
                "grep",
                "--no-color",
                "-nI",
                "-F",
                "-e",
                needle,
                self.rev,
                "--",
            ]
            if prefix:
                cmd.append(":(literal)" + prefix)
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
            )
            try:
                for data in proc.stdout:
                    row = data.decode(errors="replace").rstrip("\n").split(":", 3)
                    if (
                        len(row) == 4
                        and row[1] in self.visible
                        and row[1] not in self.changed
                    ):
                        found.append([row[1], int(row[2]), row[3][:800]])
                    if len(found) >= 16:
                        break
            finally:
                proc.stdout.close()
                proc.terminate()
                proc.wait()
            for path, body in self.changed.items():
                if path == prefix or not prefix or path.startswith(prefix + "/"):
                    found.extend(
                        [path, i, line[:800]]
                        for i, line in enumerate(body.splitlines(), 1)
                        if needle in line
                    )
            result.update(
                opened=sorted({p for p, _, _ in found[:16]}), output=found[:16]
            )
        elif op == "read":
            path = a["path"]
            start = max(1, int(a.get("start", 1)))
            count = min(240, max(1, int(a.get("count", 120))))
            lines = self.read(path).splitlines()
            selected = [
                f"{i}: {line}"
                for i, line in enumerate(lines[start - 1 : start - 1 + count], start)
            ]
            result.update(
                opened=[path],
                output="\n".join(selected)[:26000],
                total_lines=len(lines),
            )
        elif op in ("replace", "append"):
            path = a["path"]
            if path not in EDITABLE:
                raise ValueError(
                    "Writable files are the target implementation and its existing spec"
                )
            text = self.read(path)
            if op == "append":
                updated = text + a["text"]
            else:
                if not a["old"] or text.count(a["old"]) != 1:
                    raise ValueError("Old text must occur exactly once")
                updated = text.replace(a["old"], a["new"], 1)
            if len(updated.encode()) > 130000:
                raise ValueError("Edit exceeds file limit")
            self.changed[path] = updated
            result.update(output="Edited")
        elif op == "finish":
            result.update(output="Submitted")
        else:
            raise ValueError("Unknown operation")
        return result

    def injected(self):
        messages = []
        for p in ("AGENTS.md", "packages/AGENTS.md"):
            if p in self.visible:
                messages.append((p, "full", self.read(p)))
        for p in sorted(self.visible):
            if p.startswith(".agents/skills/") and p.endswith("/SKILL.md"):
                body = self.read(p)
                # Load only frontmatter name/description, never the body.
                head = body.split("---", 2)[1]
                messages.append((p, "catalog", head.strip()))
        return messages


def request(endpoint, payload):
    url = endpoint.rstrip("/") + "/chat/completions"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=210) as resp:
        return json.load(resp)


def initial(box, sensitivity):
    injected = box.injected()
    system = (
        SYSTEM + "\n" + "\n".join(f"[{kind} {p}]\n{text}" for p, kind, text in injected)
    )
    prompt = TASK
    if sensitivity:
        prompt += "\nThe target files follow in full. You may edit them immediately.\n"
        for path in EDITABLE:
            prompt += f"\n--- {path} ---\n" + box.read(path)
    return injected, [
        {"role": "system", "content": system},
        {"role": "user", "content": prompt},
    ]


def response_format():
    arguments = {
        "list": ("contains",),
        "grep": ("prefix", "text"),
        "read": ("path", "start", "count"),
        "replace": ("path", "old", "new"),
        "append": ("path", "text"),
        "finish": (),
    }
    variants = []
    for op, fields in arguments.items():
        properties = {"op": {"type": "string", "enum": [op]}}
        for field in fields:
            properties[field] = {
                "type": "integer" if field in ("start", "count") else "string"
            }
        variants.append(
            {
                "type": "object",
                "properties": properties,
                "required": ["op", *fields],
                "additionalProperties": False,
            }
        )
    array_item = {"anyOf": variants}
    spec = {
        "type": "object",
        "required": ["actions"],
        "additionalProperties": False,
        "properties": {
            "actions": {
                "type": "array",
                "items": array_item,
                "minItems": 1,
                "maxItems": 12,
            }
        },
    }
    return {
        "type": "json_schema",
        "json_schema": {"name": "workspace_actions", "strict": True, "schema": spec},
    }


def parse_actions(message, sensitivity):
    raw = (message.get("content") or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    if sensitivity and message.get("tool_calls"):
        calls = []
        for entry in message["tool_calls"]:
            fn = entry["function"]
            args = fn["arguments"]
            calls.append(
                {
                    "op": fn["name"],
                    **(json.loads(args) if isinstance(args, str) else args),
                }
            )
        return calls
    if sensitivity and "<tool_call>" in raw:
        native = []
        for piece in raw.split("<tool_call>")[1:]:
            piece = piece.lstrip()
            if piece.startswith("{"):
                item, _ = json.JSONDecoder().raw_decode(piece)
                if "name" in item and "arguments" in item:
                    args = item["arguments"]
                    item = {
                        "op": item["name"],
                        **(json.loads(args) if isinstance(args, str) else args),
                    }
                native.extend(item.get("actions", [item]))
            else:
                name = re.match(r"<function=(\w+)>", piece)
                if not name:
                    raise ValueError("Malformed native call")
                args = dict(
                    re.findall(
                        r"<parameter=(\w+)>\n?(.*?)\n?</parameter>", piece, re.DOTALL
                    )
                )
                native.append({"op": name[1], **args})
        return native
    data = json.loads(raw)
    if sensitivity and isinstance(data, dict) and "op" in data:
        return [data]
    return data["actions"]


def run_one(out, job, rev, endpoint, sensitivity=False):
    box = Workspace(out / "repo.git", rev)
    trialdir = out / "private" / job["id"]
    trialdir.mkdir(mode=0o700)
    injected, messages = initial(box, sensitivity)
    format_setting = response_format() if sensitivity else None
    with (trialdir / "transcript.jsonl").open("x") as audit:

        def event(kind, **data):
            audit.write(json.dumps({"kind": kind, **data}, ensure_ascii=False) + "\n")
            audit.flush()

        event(
            "context",
            injected=[
                {"path": p, "mode": k, "bytes": len(t.encode())} for p, k, t in injected
            ],
            messages=messages,
        )
        status = "round_limit"
        for turn in range(24):
            payload = {
                "model": MODEL,
                "messages": messages,
                "temperature": 0.6,
                "seed": job["seed"],
                "max_tokens": 2800,
                "reasoning_effort": "none",
                "stream": False,
            }
            if format_setting:
                payload["response_format"] = format_setting
            event("request", turn=turn, body=payload)
            for attempt in range(3):
                try:
                    response = request(endpoint, payload)
                    break
                except (TimeoutError, OSError, ValueError) as exc:
                    event("transport_error", error=str(exc), attempt=attempt)
                    if (
                        sensitivity
                        and getattr(exc, "code", 0) in (400, 422)
                        and format_setting.get("type") == "json_schema"
                    ):
                        format_setting = {"type": "json_object"}
                        payload["response_format"] = format_setting
                        event("format_fallback", turn=turn, body=payload)
                    if attempt == 2:
                        raise
                    time.sleep(2**attempt)
            event("response", turn=turn, body=response)
            choice = response["choices"][0]
            assistant = choice["message"].get("content") or ""
            messages.append({"role": "assistant", "content": assistant})
            try:
                actions = parse_actions(choice["message"], sensitivity)
                if not isinstance(actions, list) or not 1 <= len(actions) <= 12:
                    raise ValueError("Send 1–12 actions")
                results = []
                for action in actions:
                    try:
                        result = box.call(action)
                    except (KeyError, TypeError, UnicodeError, ValueError) as exc:
                        result = {"error": str(exc)}
                    results.append(result)
                    if result.get("op") == "finish":
                        status = "submitted"
                        break
            except (ValueError, KeyError, TypeError):
                results = [
                    {
                        "error": "Reply in the required JSON object format with an actions array."
                    }
                ]
            event("tool_results", turn=turn, items=results)
            if status == "submitted":
                break
            messages.append(
                {"role": "user", "content": json.dumps(results, ensure_ascii=False)}
            )
        event("end", status=status)
    dest = out / "blind" / job["id"]
    dest.mkdir(parents=True)
    delta = []
    for path in EDITABLE:
        old = editable_text(box.repo, box.entries, path)
        new = box.read(path)
        if new != old:
            delta.extend(
                difflib.unified_diff(
                    old.splitlines(keepends=True),
                    new.splitlines(keepends=True),
                    "a/" + path,
                    "b/" + path,
                )
            )
    (dest / "candidate.diff").write_text("".join(delta))
    (dest / "index.ts").write_text(box.read(TARGET))
    (trialdir / "submitted.spec.ts").write_text(box.read(TEST))
    print(job["id"], status, flush=True)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("action", choices=("prepare", "assign", "run"))
    args.add_argument("--out", type=Path, default=Path("/tmp/dsh-context-audit"))
    args.add_argument("--repo", type=Path, default=Path.cwd())
    args.add_argument("--endpoint", default="http://127.0.0.1:18080/v1")
    args.add_argument("--preregister", type=Path)
    args.add_argument("--sha256")
    args.add_argument("--sensitivity", action="store_true")
    a = args.parse_args()
    if not a.preregister or digest(a.preregister) != a.sha256:
        args.error("Pass the frozen preregistration file and its matching --sha256")
    lock = json.loads(a.preregister.read_text())
    if a.action == "prepare":
        prepare(a.repo, a.out, lock["baseline"], lock["minimal_root"], lock["seeds"])
        return
    if a.action == "assign":
        make_assignments(
            a.out / "private",
            json.loads((a.out / "private/conditions.json").read_text()),
            lock["seeds"],
        )
        return
    jobs = json.loads((a.out / "private/assignments.json").read_text())
    commits = json.loads((a.out / "private/conditions.json").read_text())
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = [
            pool.submit(
                run_one, a.out, j, commits[j["condition"]], a.endpoint, a.sensitivity
            )
            for j in jobs
        ]
        for f in concurrent.futures.as_completed(futures):
            f.result()


if __name__ == "__main__":
    main()
