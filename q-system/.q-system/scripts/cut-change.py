#!/usr/bin/env python3
"""Cut a change over the PR limit into parts, and prove that no line is lost (ASK-3829).

    cut-change.py plan  OWNER/NAME#N --clone DIR [--out DIR]
    cut-change.py prove OWNER/NAME#N --clone DIR [--out DIR]
    cut-change.py apply OWNER/NAME#N --clone DIR [--out DIR] [--go] [--trees DIR]

`plan` groups the changed files with cut_groups.py and writes each part as a patch in --out, taken
from the original's head. A part that cannot get under the limit by whole files is "hand".
`prove` applies all patches, the dropped ones too, to the merge base and compares the tree with the
original's. Neither makes a branch.

`apply` gives every part its own branch from main, tree, order and pull request, and closes the
original when all of them are open. Without --go it only says what it would do. A second run goes
on where the first stopped. It solves no conflict, forces no push and deletes nothing.

The last line of stdout is one JSON object. Exit codes: 0 ready, equal, dry or applied, 2 usage,
3 not equal, 4 the archived engagement, 10 a hand cut is needed, 11 a conflict with main,
12 nothing left, 13 a part is held, 75 the machine or git failed. Never 1, python's crash.
"""
from __future__ import annotations   # launchd jobs run python 3.9

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

RECORDS = re.compile(r"\.prd-os/(issues|reviews|receipts|gates|judgments|findings)\b")
OUTCOMES = {"ready": 0, "equal": 0, "usage": 2, "not-equal": 3, "archived": 4,
            "needs-a-hand-cut": 10, "conflict": 11, "nothing-left": 12, "held": 13, "dry": 0,
            "applied": 0, "machine": 75}
HERE, KIMI = Path(__file__).resolve().parent, "bedrock:us.moonshotai.kimi-k3.1"


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), Path(__file__).with_name(f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Repo:
    def __init__(self, clone):
        self.clone, self.size = clone, load("change-size")

    def raw(self, *args, data=None, env=None, ok=(0,)):
        env = {**(env or os.environ), "GIT_LITERAL_PATHSPECS": "1"}   # a file may be called [id].py
        r = subprocess.run(["git", "-C", str(self.clone), *args], input=data, capture_output=True, env=env)
        if r.returncode not in ok:
            said = RuntimeError(f"git {' '.join(args)[:200]}: {r.stderr.decode(errors='replace').strip()[:400]}")
            said.code = r.returncode
            raise said
        return r.stdout

    def git(self, *args, **kw):
        return self.raw(*args, **kw).decode(errors="surrogateescape").strip()

    def names(self, *args, **kw):
        return [n for n in self.git(*args, **kw).split("\0") if n]

    def patch(self, base, head, files):
        # `apply` reads plain a/ and b/ names, whatever the machine's own diff settings are.
        return self.raw("-c", "diff.noprefix=false", "-c", "diff.mnemonicPrefix=false", "diff", "--no-ext-diff",
                        "--no-textconv", "--binary", "--full-index", "--no-renames", base, head, "--", *files)

    def tree(self, start, patch):
        """The tree that `patch` makes of `start`, in an index of its own. A conflict raises."""
        with tempfile.TemporaryDirectory(prefix="kipi-cut-") as tmp:
            env = {**os.environ, "GIT_INDEX_FILE": f"{tmp}/index"}
            self.git("read-tree", start, env=env)
            self.git("apply", "--cached", "--3way", data=patch, env=env)
            return self.git("write-tree", env=env)

    def lines_on(self, main, tree):
        commit = self.git("-c", "user.name=cut", "-c", "user.email=cut@localhost",
                          "commit-tree", tree, "-p", main, "-m", "cut")
        return self.size.pr_size(self.clone, main, commit)["lines"]


def plan(repo, head, main, out):
    base = repo.git("merge-base", main, head)
    size = repo.size.pr_size(repo.clone, base, head)
    lines, limit = dict(size["files"]), size["limit"]
    merged, *clash = repo.names("-c", "merge.renames=false", "merge-tree", "--write-tree", "-z", "--name-only",
                                "--no-messages", main, head, ok=(0, 1))
    differs = {*clash, *repo.names("diff", "--no-renames", "--name-only", "-z", main, merged)}
    files, dropped = [], {}
    for f in repo.names("diff", "--no-renames", "--name-only", "-z", base, head):
        if RECORDS.match(f):
            dropped.setdefault(("a record of the original's order, each part gets its own", None), []).append(f)
            continue
        touched = repo.git("log", "--format=%H", f"{base}..{main}", "--", f).split()
        entry = {c: repo.git("ls-tree", c, "--", f) for c in {base, main, head, *touched}}   # mode and content
        # Main had this very file once and went on with it. If main took it back, it is not there.
        landed = [c for c in touched if entry[c] == entry[head] and entry[main] != entry[base]]
        if f in differs and not landed:
            files.append(f)
        else:
            commit = (landed[-1:] or touched[:1] or [None])[0]
            dropped.setdefault(("main has it already", commit), []).append(f)

    def text(f):   # what may name another file: all of a test, else the added lines and the imports
        whole = repo.git("show", f"{head}:{f}", ok=(0, 128))
        if repo.size.is_test_path(f):
            return whole
        # A new call can go through an import that the change does not touch.
        old = [x for x in whole.splitlines() if re.match(r"\s*(from|import|source|\.)\s", x)]
        diff = repo.patch(base, head, [f]).decode(errors="replace").splitlines()
        return "\n".join(old + [x[1:] for x in diff if x.startswith("+") and not x.startswith("+++ ")])

    status = repo.names("diff", "-M", "--diff-filter=R", "--name-status", "-z", base, head)
    renames = [(a, b) for a, b in zip(status[1::3], status[2::3]) if a in files and b in files]
    test = {f: repo.size.is_test_path(f) for f in files}
    code = {f: repo.size.is_code(f) and not test[f] for f in files}
    groups = load("cut_groups").group(lines, {f: text(f) for f in files}, renames, limit, test, code)
    out.mkdir(parents=True, exist_ok=True)
    for old in [*out.glob("part-*.patch"), *out.glob("drop-*.patch"), *out.glob("plan.json")]:
        old.unlink()
    parts, drops = [], []
    for n, (own, after) in enumerate(groups, 1):
        patch, total = repo.patch(base, head, own), sum(lines.get(f, 0) for f in own)
        (out / f"part-{n}.patch").write_bytes(patch)
        clean = not set(clash) & set(own)
        if clean:   # counted on main, where the part is going to stand
            total = repo.lines_on(main, repo.tree(main, patch))
        state = "hand" if total >= limit else "ready" if clean else "conflict"
        parts.append({"n": n, "state": state, "lines": total, "after": after, "patch": f"part-{n}.patch",
                      "files": own, "sizes": sorted(([f, lines.get(f, 0)] for f in own), key=lambda s: -s[1])})
        print(f"part {n}: {state}, {total} lines, after {after}: {' '.join(own)}")
    for n, ((why, commit), own) in enumerate(dropped.items(), 1):
        (out / f"drop-{n}.patch").write_bytes(repo.patch(base, head, own))
        drops.append({"files": own, "commit": commit, "why": why, "patch": f"drop-{n}.patch"})
        print(f"dropped, {why} {commit or ''}: {' '.join(own)}")
    (out / "plan.json").write_text(json.dumps({"head": head, "main": main, "merge_base": base, "parts": parts,
                                               "dropped": drops}, indent=1) + "\n")
    hand = [s for p in parts if p["state"] == "hand" for s in p["sizes"] if s[1]]
    clash = sorted(set(clash) & set(files))
    return {"outcome": "conflict" if clash else "needs-a-hand-cut" if hand else "ready" if parts else "nothing-left",
            "parts": len(parts), "dropped": sum(len(d["files"]) for d in drops),
            "hand": sorted(hand, key=lambda s: -s[1]), "conflict": clash}


def prove(repo, head, _main, out):
    if not (out / "plan.json").exists():
        return {"outcome": "usage", "why": "no plan here, run plan first"}
    cut = json.loads((out / "plan.json").read_text())
    if cut["head"] != head:
        return {"outcome": "machine", "why": "the head moved since the plan, plan again"}
    tree = cut["merge_base"]
    for piece in cut["parts"] + cut["dropped"]:
        try:
            tree = repo.tree(tree, (out / piece["patch"]).read_bytes())
        except (RuntimeError, FileNotFoundError) as exc:
            if getattr(exc, "code", 1) != 1:   # 1 is "does not apply"; anything else is no answer
                raise
            return {"outcome": "not-equal", "why": f"{piece['patch']} ({' '.join(piece['files'])}): {exc}"}
    wrong = repo.names("diff", "--no-renames", "--name-only", "-z", tree, head)
    return {"outcome": "not-equal" if wrong else "equal", "why": f"not as in the original: {wrong}" if wrong else ""}


def call(*argv, **kw):
    r = subprocess.run([str(a) for a in argv], capture_output=True, text=True, **kw)
    if r.returncode:
        said = (r.stderr.strip() or r.stdout.strip())[-600:]
        exc = RuntimeError(f"{' '.join(str(a) for a in argv[:5])[:160]}: exit {r.returncode}: {said}")
        exc.code = r.returncode
        raise exc
    return r.stdout.strip()


class Conflict(RuntimeError):
    """The part does not work on main as it is. A build in its tree can repair that."""


def open_part(clone, main, ticket, name, tree, patch, mark, title, body):
    """The url of the part's new pull request. What stops it raises, and the next run goes on from there."""
    git, note = ("git", "-C", tree), f"branch.{name}.kipi-cut"
    if not call("git", "-C", clone, "branch", "--list", name):
        call("git", "-C", clone, "worktree", "add", "-q", "-b", name, tree, main)
        clash = None
        try:
            call(*git, "apply", "--index", "--3way", patch)
        except RuntimeError as exc:
            if exc.code != 1:   # 1 is "does not apply"; anything else can have stopped half way
                raise
            clash = Conflict(str(exc))
        # Marked only now, when git has answered on the whole patch. A tree that a killed run left has no
        # mark, and it may lack files: to commit what is in it would delete them.
        call(*git, "config", note, mark)
        if clash:
            raise clash
        call(*git, "commit", "-q", "-m", title)
    elif call("git", "-C", clone, "config", "--default", "", "--get", note) != mark:
        raise RuntimeError(f"the branch {name} is of an older plan, or a run was killed while it made it. "
                           f"Look at it and take away the branch and its tree {tree}")
    elif not tree.exists():
        call("git", "-C", clone, "worktree", "add", "-q", tree, name)
    if call(*git, "status", "--porcelain", "--", ".", ":(exclude).prd-os"):
        raise Conflict("its tree holds lines that are not committed")
    if call(*git, "rev-list", "--count", f"{main}..HEAD") == "0":
        raise Conflict("git could put nothing of it on main, and no repair is in its tree")
    marks = [len(re.findall(r"^\+(?:<{7}|>{7}) ", text, re.M))
             for text in (call(*git, "diff", f"{main}...HEAD"), patch.read_text(errors="replace"))]
    if marks[0] > marks[1]:
        raise Conflict("a conflict marker is committed in it")
    if (tree / ".prd-os/config.json").exists():
        road = os.environ.get("KIPI_PRD_ROAD") or HERE.parents[2] / "plugins/kipi-dsse/scripts/prd_road.py"
        order = name.split("/")[1].replace(ticket.lower(), ticket)
        call(sys.executable, road, "open", ticket, "--order", order, "--repo-root", tree,
             "--from-diff", call(*git, "merge-base", "HEAD", main))
        call(*git, "add", "--", f".prd-os/issues/{order}.md")
        if call(*git, "diff", "--cached", "--name-only"):
            call(*git, "commit", "-q", "-m", f"Order opened: {order} ({ticket})")
    call(*git, "push", "-q", "-u", "origin", name)
    return call("gh", "pr", "create", "--title", title, "--body", body, "--head", name, cwd=tree).splitlines()[-1]


def apply(repo, head, main, out, slug, number, go, trees):
    proof = prove(repo, head, main, out)
    if proof["outcome"] != "equal":
        return proof
    parts = json.loads((out / "plan.json").read_text())["parts"]
    old = json.loads(call("gh", "pr", "view", number, "--repo", slug, "--json", "title,state,comments"))
    named = re.search(r"ASK-\d+", old["title"])
    if not named or not parts:
        return {"outcome": "usage", "why": "the original's title names no ticket, or no part is left"}
    ticket, held, done = named[0], [], []
    if go:   # The gate reads what an agent types and would not see the commands in here. No gate, no go.
        asked = f"git worktree add -b sana/{ticket.lower()}-cut{number} x"
        try:
            call(sys.executable, Path.home() / ".config/kipi/focus-gate/hooks/focus_gate.py",
                 input=json.dumps({"tool_name": "Bash", "cwd": str(repo.clone), "tool_input": {"command": asked}}))
        except RuntimeError as exc:
            return {"outcome": "held", "open": [], "held": [{"part": "all", "why": str(exc)}]}
    # Numbers and a link, from who may write here. The text of a finding is not for a public page.
    counts = [(re.search(r"Verdict: [A-Z ]+\.?\s+Findings: (\d+(?: \([a-z0-9, ]+\))?)", c["body"]), c["url"])
              for c in old["comments"] if c["authorAssociation"] in ("OWNER", "MEMBER", "COLLABORATOR")]
    reads = [f"{m[1]} {url}" for m, url in counts if m]
    review = f"Open findings of its last review: {reads[-1] if reads else 'none on record'}"
    for part in parts:
        n, name = part["n"], f"sana/{ticket.lower()}-cut{number}-{part['n']}"
        tree, patch = trees / name.replace("/", "-"), (out / part["patch"]).resolve()
        mark = hashlib.sha256(patch.read_bytes()).hexdigest()[:16]   # a new plan can give the number to other lines
        found = json.loads(call("gh", "pr", "list", "--repo", slug, "--head", name, "--state", "all",
                                "--json", "url,state,body"))
        mine = [p["url"] for p in found if mark in p["body"] and p["state"] != "CLOSED"]
        plain = re.sub(r" *\(ASK-[^)]*\)", "", old["title"])
        title = f"{plain}, part {n} of {len(parts)} ({ticket})"
        body = (f"Part {n} of {len(parts)} of #{number}, which is over the size limit. "
                "Its lines are the original's, but for a repair where main was in the way.\n\n"
                f"Lands after: {', '.join(f'part {a}' for a in part['after']) or 'nothing'}.\n{review}\nCut: {mark}\n\n"
                "\N{ROBOT FACE} Generated with [Claude Code](https://claude.com/claude-code)")
        if mine:
            done.append([n, mine[0]])
        elif found:
            held.append({"part": n, "why": f"{found[0]['url']} is closed, or it is a part of an older plan"})
        elif part["state"] == "hand":
            held.append({"part": n, "why": "needs a hand cut", "sizes": part["sizes"]})
        elif not go:
            print(f"would open part {n}, {part['state']}, {part['lines']} lines: {name}")
        else:
            try:
                done.append([n, open_part(repo.clone, main, ticket, name, tree, patch, mark, title, body)])
            except Conflict as exc:
                ask = (f"Repair this part of a change so that it works on main. The part: {patch}. "
                       f"It stopped at: {exc}\n{review}")
                build = shlex.join(["bash", str(HERE / "fleet-run.sh"), "build", "--model", KIMI,
                                    "--dir", str(tree), "--", ask])
                commit = " && ".join(shlex.join(["git", "-C", str(tree), *a])
                                     for a in (["add", "-A", "--sparse"], ["commit", "-m", title]))
                held.append({"part": n, "why": str(exc), "next": f"{build} && {commit}, then apply again"})
            except RuntimeError as exc:
                held.append({"part": n, "why": str(exc), "next": "solve this outside of the part, then apply again"})
    if go and not held and old["state"] == "OPEN":
        listed = "\n".join(f"- part {n}: {url}" for n, url in done)
        call("gh", "pr", "close", number, "--repo", slug, "--comment",
             "Over the size limit, so it goes on in parts. The cut lost no line of this change. If a part did not "
             f"work on main, it was repaired in its own pull request.\n{listed}")
    return {"outcome": "held" if held else "applied" if go else "dry", "open": done, "held": held}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("verb", choices=("plan", "prove", "apply"))
    ap.add_argument("pr", metavar="OWNER/NAME#N")
    ap.add_argument("--clone", required=True, type=lambda p: Path(p).resolve())
    ap.add_argument("--out", type=Path)
    ap.add_argument("--go", action="store_true", help="apply: really open the parts")
    ap.add_argument("--trees", type=Path, default=Path.home() / ".local/state/kipi/wt")
    args = ap.parse_args(argv)
    slug, _, number = args.pr.partition("#")
    out = args.out or Path.home() / ".local/state/kipi/cuts" / f"{slug.replace('/', '__')}-{number}"
    answer = {"verb": args.verb, "pr": args.pr, "plan": str(out)}
    try:
        repo = Repo(args.clone)
        if not (re.fullmatch(r"[\w.-]+/[\w.-]+", slug) and number.isdigit()):
            answer.update(outcome="usage", why=f"{args.pr} is no OWNER/NAME#N")
        # RULE-2026-10-23-B, asked before anything in the clone is read. A guard with no answer raises.
        elif load("pr-owner").archived(str(args.clone), slug):
            answer.update(outcome="archived", why="the archive guard refuses this repository")
        elif not re.sub(r"\.git$", "", repo.git("remote", "get-url", "origin")).replace(":", "/").endswith(f"/{slug}"):
            answer.update(outcome="usage", why=f"{args.clone} is no clone of {slug}")
        else:
            branch = re.search(r"refs/heads/(\S+)\s+HEAD", repo.git("ls-remote", "--symref", "origin", "HEAD"))[1]
            refs = f"refs/kipi-cut/{number}", f"refs/remotes/origin/{branch}"
            repo.git("fetch", "-q", "origin", f"+refs/pull/{number}/head:{refs[0]}", f"+refs/heads/{branch}:{refs[1]}")
            commits = [repo.git("rev-parse", r) for r in refs]
            more = (slug, number, args.go, args.trees.resolve()) if args.verb == "apply" else ()
            answer.update({"plan": plan, "prove": prove, "apply": apply}[args.verb](repo, *commits, out, *more))
    except Exception as exc:   # noqa: BLE001 - a crash is the machine's answer, never exit 1
        answer.update(outcome="machine", why=f"{type(exc).__name__}: {exc}")
    print(json.dumps(answer))
    return OUTCOMES[answer["outcome"]]


if __name__ == "__main__":
    sys.exit(main())
