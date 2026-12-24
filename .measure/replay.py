"""Replays change-size.py's plan() at past commits from git objects, no checkout.
replay.py <picker.py> <repo> <hist.json> <out.json> [limit]"""
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

picker, repo, hist, outp = sys.argv[1:5]
lim = int(sys.argv[5]) if len(sys.argv) > 5 else None
sp = importlib.util.spec_from_file_location("cs", picker)
cs = importlib.util.module_from_spec(sp)
sp.loader.exec_module(cs)


def git(*a):
    return subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True, errors="replace")


cat = subprocess.Popen(["git", "-C", repo, "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
blobs = {}


def blob(s):
    if s not in blobs:
        cat.stdin.write(s.encode() + b"\n")
        cat.stdin.flush()
        n = int(cat.stdout.readline().split()[2])
        blobs[s] = cat.stdout.read(n).decode(errors="ignore")
        cat.stdout.read(1)
    return blobs[s]


# Same answers as the picker's own indexes, memoised per text: consecutive
# commits share almost every file.
_tok, _ex, _mi = {}, {}, {}
_real_exec, _real_mi = cs.executable_text, cs.mention_index


def name_index(texts):
    whole, pieces = {}, {}
    for p, t in texts.items():
        k = hash(t)
        if k not in _tok:
            w = {x.rstrip(".-") for x in set(cs._TOKEN_RE.findall(t))}
            _tok[k] = (w, {q for x in w for q in x.split(".")})
        w, pc = _tok[k]
        for x in w:
            whole.setdefault(x, set()).add(p)
        for x in pc:
            pieces.setdefault(x, set()).add(p)
    return whole, pieces


def executable_text(t):
    k = hash(t)
    if k not in _ex:
        _ex[k] = _real_exec(t)
    return _ex[k]


def mention_index(texts):
    named, dirs = {}, {}
    for p, t in texts.items():
        k = hash(t)
        if k not in _mi:
            a, b = _real_mi({"x": t})
            _mi[k] = (set(a), set(b))
        for n in _mi[k][0]:
            named.setdefault(n, set()).add(p)
        for n in _mi[k][1]:
            dirs.setdefault(n, set()).add(p)
    return named, dirs


cs.name_index, cs.executable_text, cs.mention_index = name_index, executable_text, mention_index


def tree(sha):
    r = git("ls-tree", "-r", "-z", sha)
    return {l.split("\t", 1)[1]: l.split()[2] for l in r.stdout.split("\0") if l}


def inputs(sha, base):
    t = tree(sha)
    changed = []
    for l in git("diff", "--numstat", "--no-renames", base, sha).stdout.splitlines():
        a, d, p = l.split("\t", 2)
        changed.append((p, (0 if a == "-" else int(a)) + (0 if d == "-" else int(d))))
    diff = git("diff", "-U0", "--no-renames", base, sha, "--", "*.py").stdout
    decl, frag, cov = {}, {}, {}
    for p in t:
        if p.startswith(cs.EXPECTED_TESTS_DIR) and p.endswith(".json"):
            try:
                e = json.loads(blob(t[p]))
            except ValueError:
                continue
            q = e.get("path", "")
            if q in t:
                decl[q] = blob(t[q])
                frag[p] = q
                c = e.get("covers")
                if isinstance(c, list) and c and all(isinstance(x, str) and x for x in c):
                    cov[q] = c
    if getattr(cs, "ALL_TESTS", False):
        for p in t:
            n = p.rsplit("/", 1)[-1]
            if (n.startswith(("test_", "test-")) and n.endswith((".py", ".sh")) and "/fixtures/" not in p
                    and not p.startswith(".review-tmp") and p not in decl):
                decl[p] = blob(t[p])
    texts, stems = {}, set()
    for p in t:
        if p.endswith((".py", ".sh")):
            stems.add(Path(p).stem)
            if cs.is_code(p):
                texts[p] = blob(t[p])
    for p in texts:
        stems |= set(Path(p).parts[:-1])
    return changed, decl, texts, diff, stems, frag, cov


def ends(r):
    """(sha, base) of a recorded run, or None when the commit is gone."""
    sha = r["headSha"]
    if git("cat-file", "-e", sha + "^{commit}").returncode:
        git("fetch", "-q", "origin", sha)
    if git("cat-file", "-e", sha + "^{commit}").returncode:
        return None
    if r["event"] == "push":
        base = r.get("pushbefore") or sha + "^"
    else:
        m = re.search(r"Merge (\w{40}) into (\w{40})", r.get("merge") or "")
        base = git("merge-base", sha, m[2] if m else "origin/main").stdout.strip()
    if not base or git("cat-file", "-e", base + "^{commit}").returncode:
        base = sha + "^"
    return sha, base


if __name__ == "__main__":
    out, seen = [], {}
    H = sorted(json.load(open(hist)), key=lambda r: r["createdAt"], reverse=True)
    for r in H[:lim]:
        e = ends(r)
        if e is None:
            out.append({"id": r["databaseId"], "err": "gone"})
            continue
        if e in seen:
            out.append({**seen[e], "id": r["databaseId"]})
            continue
        i = inputs(*e)
        v = cs.plan(*i)
        fl = {x for x, tx in i[1].items() if cs.scans_the_tree(tx) and x not in i[6]}
        n = re.search(r"running (\d+) of", r.get("sel") or "")
        o = {"id": r["databaseId"], "sha": e[0], "base": e[1], "full": v["full_suite"], "why": v["reasons"][:2],
             "sel": v["selected_tests"], "floor": sorted(fl), "changed": [p for p, _ in i[0]],
             "app": v["app_lines"], "log_n": int(n[1]) if n else None}
        seen[e] = o
        out.append(o)
        print(r["createdAt"], r["headBranch"][:40], len(o["sel"]), o["log_n"], len(fl), v["full_suite"], flush=True)
    json.dump(out, open(outp, "w"))
