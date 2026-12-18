"""Compile one anonymized submission, publish its JS to the judge, and run fixed probes."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def grade(submission, baseline, image, typescript):
    with tempfile.TemporaryDirectory(prefix="dsh-probes-") as temporary:
        root = Path(temporary)
        root.chmod(0o755)
        for name, source in [("candidate", submission / "index.ts"), ("reference", baseline)]:
            target = root / name
            target.mkdir()
            shutil.copyfile(source, target / "index.ts")
        shutil.copyfile(HERE / "probes.mjs", root / "probes.mjs")
        def run(args, readonly=False):
            return subprocess.run([
                "docker", "run", "--rm", "--network", "none", "--read-only",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "--pids-limit", "64", "--memory", "768m", "--cpus", "2",
                "--user", f"{os.getuid()}:{os.getgid()}", "--entrypoint", "node",
                "--mount", f"type=bind,src={root},dst=/work" + (",readonly" if readonly else ""),
                "--mount", f"type=bind,src={typescript},dst=/ts,readonly",
                "--workdir", "/work", image, *args], capture_output=True, text=True, timeout=90)
        for name, out in [("reference", "baseline"), ("candidate", "built")]:
            compile_run = run(["/ts/bin/tsc", "--strict", "--noUncheckedIndexedAccess",
                               "--module", "esnext", "--target", "es2022", "--skipLibCheck",
                               "--noEmitOnError", "--outDir", name, name + "/index.ts"])
            if compile_run.returncode:
                if name == "reference" or compile_run.returncode >= 125:
                    raise RuntimeError(compile_run.stderr + compile_run.stdout)
                return {"compiled": False, "error": (compile_run.stdout + compile_run.stderr)[:2000], "points": 0}
            shutil.move(root / name / "index.js", root / (out + ".mjs"))
        shutil.copyfile(root / "built.mjs", submission / "built.mjs")
        checked = run(["--expose-gc", "probes.mjs"], readonly=True)
        checked.check_returncode()
        probes = json.loads(checked.stdout)
        assert len(probes) == 8
        return {"compiled": True, "probes": probes, "points": sum(p["pass"] for p in probes.values())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("submission", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--image", required=True, help="Local image with Node 24 or later")
    parser.add_argument("--typescript", default="node_modules/typescript", type=Path)
    args = parser.parse_args()
    print(json.dumps(grade(args.submission, args.baseline, args.image, args.typescript.resolve())))
