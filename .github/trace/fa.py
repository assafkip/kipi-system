"""Run ONE declared test while fatrace listens (no ptrace): every checkout file opened, by whom."""
import json, os, re, signal, subprocess, sys, time
from pathlib import Path
root = Path.cwd().resolve(); test = sys.argv[1]; out = Path(sys.argv[2]); R = str(root)
frag = next(json.loads(p.read_text()) for p in (root/"q-system/.q-system/capability/expected_tests").glob("*.json")
            if json.loads(p.read_text()).get("path") == test)
runner = frag.get("runner") or ("bash" if test.endswith(".sh") else "python3")
cmd = ["python3", "-m", "pytest", test, "-q", "-p", "no:cacheprovider"] if runner == "pytest" else [runner, str(root/test)]
if os.path.exists("/tmp/pylist.log"): os.unlink("/tmp/pylist.log")
ls = set(subprocess.run(["git", "ls-files"], capture_output=True, text=True).stdout.splitlines())
err = open("/tmp/fa.err", "w")
fa = subprocess.Popen(["sudo", "fatrace", "-o", "/tmp/fa.log"], stderr=err, stdin=subprocess.DEVNULL); time.sleep(3)
(root/"README.md").read_bytes()   # the marker: a listener that heard nothing is no answer
t = time.time()
r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL, timeout=1500)
sec = time.time() - t; time.sleep(2); subprocess.run(["sudo", "pkill", "-INT", "fatrace"]); time.sleep(1)
read, dirs = {}, {}
for line in open("/tmp/fa.log", errors="replace"):
    m = re.match(r"(.*?)\((\d+)\):? ?:? ([A-Z<>+]+)\s+(/.*)$", line.rstrip("\n"))
    if not m or not m[4].startswith(R + "/"): continue
    p = m[4][len(R)+1:]
    if p in ls: read.setdefault(p, set()).add(m[1])
    elif p.startswith(".git/"): read.setdefault(".git", set()).add(m[1])
py = {}
if os.path.exists("/tmp/pylist.log"):
    for l in open("/tmp/pylist.log"):
        l = l.strip()
        if l == R or l.startswith(R + "/"): py[l[len(R)+1:] or "."] = 1
assert "README.md" in read, "the listener heard nothing: " + open("/tmp/fa.err").read()
out.mkdir(parents=True, exist_ok=True)
(out/(test.replace("/", "__") + ".json")).write_text(json.dumps({"test": test, "rc": r.returncode, "seconds": round(sec), "how": "fatrace",
    "read": {k: sorted(v) for k, v in sorted(read.items()) if k != "README.md" or len(v) > 1 or r.returncode}, "stat": [], "miss": [], "listed": {}, "pylisted": py,
    "git": {}, "relative": 0, "err": open("/tmp/fa.err").read()[-500:], "tail": (r.stdout + r.stderr)[-1500:]}, indent=0))
print(test, "rc", r.returncode, round(sec), "s read", len(read), open("/tmp/fa.err").read()[-200:])
