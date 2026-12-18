"""Join independent judgments only after sealing submissions; apply the registered median rule."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
from statistics import median


def choose(scores):
    if set(scores) != {"A", "B", "C"} or any(len(batch) != 3 for batch in scores.values()):
        raise ValueError("Require three complete replicates for each condition")
    winner = "C"
    for challenger in ("B", "A"):
        if median(scores[challenger]) >= median(scores[winner]) + 2:
            winner = challenger
    return winner


def score(batch, judgments, masked):
    results = batch / "results"
    def read(path):
        return json.loads(path.read_text())

    trials = read(results / "verified-trials.json")
    scores = defaultdict(dict)
    rows = []
    for run in trials:
        key = run["id"]
        packet = batch / "blind" / key
        automated = read(results / "automated" / (key + ".json"))
        # For an unsuccessful compilation the judge sees the diff and an empty JS artifact.
        built = (packet / "built.mjs").read_bytes() if automated["compiled"] else b""
        digest = hashlib.sha256((packet / "candidate.diff").read_bytes() + b"\x00" + built).hexdigest()[:12]
        if digest != masked[key]:
            raise ValueError("Judged packet differs from submission " + key)
        judge = read(judgments / (digest + ".json"))
        categories = [judge["test"], judge["implementation"]]
        if any(type(value) is not int or value not in (0, 1) for value in categories):
            raise ValueError("Invalid judge score " + key)
        total = automated["points"] + sum(categories)
        group = scores[run["condition"]]
        if run["seed"] in group:
            raise ValueError("Duplicate matched seed")
        group[run["seed"]] = total
        rows.append({"condition": run["condition"], "seed": run["seed"], "id": key,
                     "packet": digest, "automated": automated["points"], "judge": categories,
                     "total": total, "reason": judge["reason"]})
    if len({tuple(sorted(s)) for s in scores.values()}) != 1:
        raise ValueError("Incomplete matched blocks")
    batches = {condition: [s[seed] for seed in sorted(s)] for condition, s in scores.items()}
    return {"submissions": rows, "scores": batches, "medians": {k: median(v) for k,v in batches.items()},
            "selection": choose(batches)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    parser.add_argument("judgments", type=Path)
    parser.add_argument("packets", type=Path)
    args = parser.parse_args()
    print(json.dumps(score(args.batch, args.judgments, json.loads(args.packets.read_text())), indent=2))
