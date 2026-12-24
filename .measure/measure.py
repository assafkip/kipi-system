"""ASK-7719, measurement branch only, never merged.
measure.py <shard> <of> <time|trace> <outdir>: runs the declared tests of one
shard through capability-gate.py's own run_tests and writes seconds per test; in
trace mode each test runs under strace and the raw file trace is reduced to the
repo paths it opened, listed or looked up."""
import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path

shard, of, mode, out = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
root = Path(".").resolve()
out.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(root / "q-system/.q-system/scripts"))
spec = importlib.util.spec_from_file_location("cg", root / "q-system/.q-system/scripts/capability-gate.py")
cg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cg)
errors, notes = [], []
m = cg.load_manifest(root, errors)
# ASK-7804: the test files with NO declaration, run the gate's way.
import subprocess
declared = {e["path"] for e in m["expected_tests"]}
found = [f for f in subprocess.run(["git", "ls-files"], capture_output=True, text=True, check=True).stdout.splitlines()
         if re.fullmatch(r"test_.*\.py|.*_test\.py|test[-_].*\.(py|sh)", f.split("/")[-1])
         and "/fixtures/" not in f and f not in declared]
runner = lambda f: "bash" if f.endswith(".sh") else "pytest"
und = [{"path": f, "runner": runner(f), "timeout_s": 600} for f in sorted(found)]
tests = sorted([e for e in m["expected_tests"] if not e.get("quarantine")] + und, key=lambda e: e["path"])[shard::of]
print("undeclared", len(found), flush=True)
rows, real = {}, cg.run_contained
R = str(root)
CALL = re.compile(r'^\d+\s+(\w+)\((.*)$')
STR = re.compile(r'"((?:[^"\\]|\\.)*)"')
CWD = re.compile(r'AT_FDCWD<([^>]*)>')
DFD = re.compile(r'^(\d+)<([^>]*)>')


def reduce(raw):
    o, l, s = set(), set(), set()
    for line in open(raw, errors="replace"):
        c = CALL.match(line)
        if not c:
            continue
        name, rest = c.groups()
        if name.startswith("getdents"):
            d = DFD.match(rest)
            if d and d.group(2).startswith(R):
                l.add(os.path.relpath(d.group(2), R))
            continue
        q = STR.search(rest)
        if not q:
            continue
        p = q.group(1)
        if not p.startswith("/"):
            b = CWD.search(rest) or DFD.match(rest)
            if not b:
                continue
            p = os.path.join(b.groups()[-1], p)
        p = os.path.normpath(p)
        if p != R and not p.startswith(R + "/"):
            continue
        rel = os.path.relpath(p, R)
        ok = "= -1" not in line
        if ok and name.startswith(("open", "exec")):
            o.add(rel)
        else:
            s.add(rel + ("" if ok else " MISSING"))
    return sorted(o), sorted(l), sorted(s - o)


def wrapped(cmd, cwd, env, timeout):
    full = next(c for c in cmd if c.startswith(R))
    rel = os.path.relpath(full, R)
    raw = out / (rel.replace("/", "__") + ".raw")
    if mode == "trace":
        cmd = [os.environ["STRACE"], "-f", "-qq", "-y", "-s", "400",
               "--seccomp-bpf", "-z", "-e", "trace=open,openat,openat2,execve", "-o", str(raw)] + cmd
        timeout *= 2
    t = time.monotonic()
    r = real(cmd, cwd, env, timeout)
    sec = time.monotonic() - t
    row = {"s": round(sec, 1), "rc": r.returncode, "to": r.timed_out}
    if r.returncode:
        row["tail"] = (r.stdout + r.stderr)[-1500:]
    if mode == "trace" and raw.exists():
        row["open"], row["list"], row["stat"] = reduce(raw)
        row["raw_mb"] = round(raw.stat().st_size / 1e6, 1)
        raw.unlink()
    rows[rel] = row
    print(f"{sec:7.1f} rc={r.returncode} to={r.timed_out} {rel}", flush=True)
    return r


cg.run_contained = wrapped
t0 = time.monotonic()
cg.run_tests(root, {**m, "expected_tests": tests}, "skeleton", errors, notes)
print("shard wall", round(time.monotonic() - t0), notes[-1], len(errors))
(out / f"{mode}-{shard}.json").write_text(json.dumps({
    "wall": time.monotonic() - t0, "tests": rows,
    "entries": {e["path"]: {k: e.get(k) for k in ("serial", "timeout_s", "runner")} for e in tests}}))
