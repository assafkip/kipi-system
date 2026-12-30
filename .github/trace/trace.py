"""Run ONE declared test under strace; write which checkout paths it read, missed, listed, and its git calls."""
import json, os, re, subprocess, sys, time
from pathlib import Path
root = Path.cwd().resolve(); test = sys.argv[1]; out = Path(sys.argv[2])
frag = next(json.loads(p.read_text()) for p in (root/"q-system/.q-system/capability/expected_tests").glob("*.json")
            if json.loads(p.read_text()).get("path") == test)
runner = frag.get("runner") or ("bash" if test.endswith(".sh") else "python3")
cmd = ["python3", "-m", "pytest", test, "-q", "-p", "no:cacheprovider"] if runner == "pytest" else [runner, str(root/test)]
if os.path.exists("/tmp/pylist.log"): os.unlink("/tmp/pylist.log")
t = time.time()
env = dict(os.environ, KIPI_REPO_ROOT=str(root)) if False else os.environ
r = subprocess.run(["strace", "-f", "--seccomp-bpf", "-qq", "-y", "-s", "4096", "-e", "signal=none",
                    "-e", "trace=openat,open,execve,newfstatat,stat,lstat,access,faccessat,faccessat2,statx,readlink,readlinkat,getdents64,chdir",
                    "-o", "/tmp/trace.log", *cmd], capture_output=True, text=True, errors="replace")
sec = time.time() - t
R = str(root)
ls = set(subprocess.run(["git", "ls-files"], capture_output=True, text=True).stdout.splitlines())
read, stat, miss, listed, gits, comm, cwd, rel = {}, set(), set(), {}, {}, {}, {}, 0
q = re.compile(r'"((?:[^"\\]|\\.)*)"')
at = re.compile(r'\((?:AT_FDCWD|\d+)<([^>]*)>, "((?:[^"\\]|\\.)*)"')
def add(p):
    p = os.path.normpath(p)
    return p[len(R)+1:] if p.startswith(R + "/") else ("." if p == R else None)
for line in open("/tmp/trace.log", errors="replace"):
    m = re.match(r"(\d+)\s+(\w+)\((.*)", line)
    if not m: continue
    pid, call, rest = m.groups(); bad = " = -1 " in line
    if call == "getdents64":
        d = re.search(r"\d+<([^>]*)>", rest)
        p = add(d.group(1)) if d else None
        if p is not None: listed.setdefault(p, set()).add(comm.get(pid, "?"))
        continue
    if call == "execve":
        if bad: continue
        a = q.findall(rest); comm[pid] = os.path.basename(a[0]) if a else "?"
        if comm[pid] == "git":
            g = " ".join(a[1:])[:300]; gits[g] = gits.get(g, 0) + 1
        f = a[0] if a else ""
        # an interpreter's script arrives as an argument, and is opened too; the open names it
    elif at.search("(" + rest):
        b, f = at.search("(" + rest).groups(); f = f if f.startswith("/") else b + "/" + f
    else:
        a = q.findall(rest); f = a[0] if a else ""
    if not f.startswith("/"): rel += 1; continue
    p = add(f)
    if p is None: continue
    if bad: miss.add(p) if "ENOENT" in line else None
    elif call in ("openat", "open", "execve"):
        if "O_DIRECTORY" not in rest and p in ls: read.setdefault(p, set()).add(comm.get(pid, "?"))
        elif p.startswith(".git/"): read.setdefault(".git", set()).add(comm.get(pid, "?"))
    elif p in ls: stat.add(p)
py = {}
if os.path.exists("/tmp/pylist.log"):
    for l in open("/tmp/pylist.log"):
        p = add(l.strip()) if l.startswith("/") else None
        if p is not None: py[p] = py.get(p, 0) + 1
out.mkdir(parents=True, exist_ok=True)
S = lambda d: {k: sorted(v) for k, v in sorted(d.items())}
(out/(test.replace("/", "__") + ".json")).write_text(json.dumps({"test": test, "rc": r.returncode, "seconds": round(sec),
    "read": S(read), "stat": sorted(stat - set(read)), "miss": sorted(m for m in miss if "__pycache__" not in m)[:3000],
    "listed": S(listed), "pylisted": py, "git": gits, "relative": rel, "tail": (r.stdout + r.stderr)[-1500:]}, indent=0))
print(test, "rc", r.returncode, round(sec), "s read", len(read), "stat", len(stat), "listed", len(listed), "pylisted", len(py))
