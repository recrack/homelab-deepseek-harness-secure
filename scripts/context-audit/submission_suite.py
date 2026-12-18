"""Run a submitted package suite on its own implementation in an isolated container."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def run_suite(source, tests, modules, image):
    with tempfile.TemporaryDirectory(prefix="retention-suite-") as temporary:
        root = Path(temporary)
        root.chmod(0o755)
        (root / "node_modules").mkdir()
        shutil.copyfile(source, root / "index.ts")
        shutil.copyfile(tests, root / "output-retention.spec.ts")
        (root / "vitest.config.mjs").write_text(
            "export default { resolve: { alias: { '@deepseek-ai/dsh-output-retention': "
            "'/work/index.ts' } }, test: { cache: false, include: ['*.spec.ts'] } };\n"
        )
        result = subprocess.run([
            "docker", "run", "--rm", "--read-only", "--network", "none",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--memory", "1g", "--pids-limit", "96", "--cpus", "2",
            "--user", f"{os.getuid()}:{os.getgid()}",
            "--tmpfs", "/tmp:mode=1777",
            "--mount", f"type=bind,src={root},dst=/work,readonly",
            "--mount", f"type=bind,src={modules.resolve()},dst=/work/node_modules,readonly",
            "--tmpfs", "/work/node_modules/.vite:mode=1777",
            "--tmpfs", "/work/node_modules/.vite-temp:mode=1777",
            "--workdir", "/work", "--entrypoint", "node", image,
            "node_modules/vitest/vitest.mjs", "run", "--config", "vitest.config.mjs",
            "--maxWorkers", "1", "--configLoader", "native", "--reporter=json",
        ], capture_output=True, text=True, timeout=120)
        if not result.stdout.strip():
            raise RuntimeError(result.stderr[-2000:])
        report = json.loads(result.stdout)
        if report["numTotalTests"] == 0 or result.returncode not in (0, 1):
            raise RuntimeError("Test runner failed to execute the submitted suite")
        return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("tests", type=Path)
    cli.add_argument("--modules", type=Path, default=Path("node_modules"))
    cli.add_argument("--image", required=True)
    args = cli.parse_args()
    result = run_suite(args.source, args.tests, args.modules, args.image)
    print(json.dumps(result))
    raise SystemExit(0 if result["success"] else 1)
