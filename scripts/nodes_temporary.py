"""Node ids that the integration parts of two ci.yml select (temporary)."""
import hashlib, json, os, subprocess, sys, tempfile
from collections import Counter
from pathlib import Path
import yaml

STUB = '#!/bin/sh\nexec "$REAL" -c "import json,os,sys;open(os.environ[\'LOG\'],\'a\').write(json.dumps(sys.argv[1:])+chr(10))" "$@"\n'
bin_ = Path(tempfile.mkdtemp())
for n in ("python", "mpirun"):
    (bin_ / n).write_text(STUB); (bin_ / n).chmod(0o755)
cache = {}

def collect(args):
    """Collect, in reality, the selection of one recorded command."""
    a = args[args.index("pytest") + 1:]
    if tuple(a) not in cache:
        r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", *a], capture_output=True, text=True)
        assert r.returncode in (0, 5), r.stdout[-3000:] + r.stderr[-2000:]
        cache[tuple(a)] = [l for l in r.stdout.splitlines() if "::" in l]
    return cache[tuple(a)]

def selected(path):
    job = yaml.safe_load(Path(path).read_text())["jobs"]["integration"]
    steps = {s.get("name", ""): s.get("run") for s in job["steps"]}
    out = {}
    for mode in ("Integration tests", "Integration tests with MPI (2 processes)"):
        ids = Counter()
        for p in job["strategy"]["matrix"]["include"]:
            log = Path(tempfile.mktemp()); log.touch()
            env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "REAL": sys.executable, "LOG": str(log),
                   "FOLDERS": p["folders"], "WITHOUT": p.get("without", ""), "ELSEWHERE": job["env"]["ELSEWHERE"]}
            subprocess.run(["bash", "-e", "-c", steps[mode]], env=env, check=True, stdout=subprocess.DEVNULL)
            calls = [json.loads(l) for l in log.read_text().splitlines()]
            n = sum((collect(c) for c in calls), [])
            print(f"{mode[:30]:30s} {p['part']:36s} commands {len(calls)} tests {len(n)}", flush=True)
            ids.update(n)
        out[mode] = ids
    return out

before, after = (selected(p) for p in sys.argv[1:3])
bad = 0
for mode in before:
    b, a = before[mode], after[mode]
    digest = [hashlib.sha256("\n".join(sorted(x)).encode()).hexdigest()[:16] for x in (b, a)]
    print(mode, "| before", len(b), "after", len(a), "| lost", sorted(b - a)[:5], "new", sorted(a - b)[:5],
          "| repeated", sum(v > 1 for v in a.values()), digest)
    bad += b != a or not b
sys.exit(bad)
