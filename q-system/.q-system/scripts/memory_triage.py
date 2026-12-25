#!/usr/bin/env python3
"""memory_triage: sort every rule-stating memory note into one class, read-only.

Founder, 2026-12-15: "Memory notes are useless. They should be enforced in code."
capability-claim-lint.py --memory-sweep counted 1,379 notes that state a rule and
0 held by wired code. That number mixes six different things, and only one of
them is the backlog the founder meant:

  HELD               the note carries a wired held_by (the lint's own pass).
  SUPERSEDED         a later ruling replaced it. Named: which file, which Rule-ID.
  ENFORCED-ELSEWHERE a rule file's `Enforced by:` or a code file already holds the
                     Rule-ID or the note's name. Named: the enforcer.
  DELIVERED          the words reach the model through lessons-inject.py, and nothing
                     checks the act. Delivery is not enforcement.
  HISTORY            a dated event, a status or a measurement, no standing rule.
  ACTIVE-UNENFORCED  a standing behavioural rule with no code. The real backlog.

Every signal is deterministic (Rule-ID cross-reference, supersession wording in
rule files and memory indexes, frontmatter type, event words). Zero model calls:
a model that misreads a rule as HISTORY would hide it from the count, so the
cheap proxy here fails toward ACTIVE-UNENFORCED, never toward reassurance.

The one writer of the sidecar (default ~/.local/state/kipi/memory-triage.json,
KIPI_MEMORY_TRIAGE overrides). capability-claim-lint.py --memory-sweep reads it
and stops counting a HISTORY or SUPERSEDED note as a rule, but only while the
note's sha256 still matches: an edited note is judged again from scratch.
Notes are never written.
"""
from __future__ import annotations

import argparse
import datetime
import glob
import importlib.util
import json
import os
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLASSES = ("HELD", "SUPERSEDED", "ENFORCED-ELSEWHERE", "DELIVERED", "HISTORY",
           "ACTIVE-UNENFORCED")
# The classes the sweep stops counting as rules. HELD is already a pass and
# ENFORCED-ELSEWHERE is still a rule (held by linkage, not by the note's own held_by).
DROP_FROM_SWEEP = ("HISTORY", "SUPERSEDED")
# DELIVERED stays in the sweep: the words reached the model, and no code checks
# the act, so the note is still unheld. Only HISTORY and SUPERSEDED leave.
# Tests that prove lessons-inject.py delivers a ruling, not that the ruling's act
# is checked. A note held only by one of these is DELIVERED, never ENFORCED.
DELIVERY_HOLDERS = {"test_memory_rulings_held_f2.py"}
CODE_SUFFIXES = (".py", ".sh", ".js", ".mjs", ".ts")
SKIP_DIRS = {"node_modules", "__pycache__", "quarantine", "review-trees", "browser-profiles",
             "backups", "archive", "pinned", "review-scratch", "worktrees", "fleet-env-backups-2026-07-10"}
GATE_HOME = re.compile(r"gate|guard|watch|hooks|^bin$|-ack$")
TOKEN_RE = re.compile(r"RULE-\d{4}-\d{2}-\d{2}-[A-Za-z0-9-]+|[A-Za-z0-9][A-Za-z0-9_-]{11,}")


def _lint():
    spec = importlib.util.spec_from_file_location("ccl", HERE / "capability-claim-lint.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sidecar_path() -> Path:
    env = os.environ.get("KIPI_MEMORY_TRIAGE")
    return Path(env) if env else Path.home() / ".local/state/kipi/memory-triage.json"


def default_note_globs() -> list[str]:
    return [str(Path.home() / ".claude/projects/*/memory/*.md"),
            str(Path.home() / ".claude/agent-memory/*/*.md")]


def default_roots() -> list[Path]:
    """Repo roots from the instance registry next to this skeleton."""
    reg = HERE.parent.parent.parent / "instance-registry.json"
    roots = [HERE.parent.parent.parent]
    try:
        d = json.loads(reg.read_text(encoding="utf-8"))
        for e in [d.get("skeleton", {})] + list(d.get("instances", [])):
            p = e.get("path") if isinstance(e, dict) else None
            if p and Path(p).is_dir():
                roots.append(Path(p))
    except (OSError, ValueError):
        pass
    seen, out = set(), []
    for r in roots:
        k = os.path.realpath(r)
        if k not in seen:
            seen.add(k)
            out.append(Path(k))
    return out


def _read(p) -> str:
    try:
        return Path(p).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def is_delivery_holder(path: str) -> bool:
    return Path(path).name in DELIVERY_HOLDERS


# ------------------------------------------------------------------ corpus
def rule_text_files(roots: list[Path], home: Path, note_globs: list[str]) -> list[Path]:
    """Files whose prose can supersede a note: rule files, CLAUDE.md, agent files,
    decision logs, and the memory indexes (MEMORY.md) beside the notes."""
    pats = [home / ".claude/CLAUDE.md", home / ".claude/rules/*.md", home / ".claude/agents/*.md"]
    for r in roots:
        pats += [r / "CLAUDE.md", r / ".claude/rules/*.md", r / "canonical/decisions.md",
                 r / "*/canonical/decisions.md"]
    out = {os.path.realpath(f) for p in pats for f in glob.glob(str(p))}
    for g in note_globs:
        out |= {os.path.realpath(f) for f in glob.glob(str(Path(g).parent / "MEMORY.md"))}
    return [Path(f) for f in sorted(out)]


def code_files(roots: list[Path], home: Path, extra: list[Path]) -> list[Path]:
    """Where an enforcer can live. Bounded dirs, not whole repos: a walk of every
    instance tree costs minutes and the gates live in these places."""
    dirs = [home / ".claude/hooks", home / ".config/kipi"]
    for r in roots:
        dirs += [r / "q-system/.q-system/scripts", r / "q-system/hooks", r / "plugins"]
    out: dict = {}
    for d in dirs:
        if not d.is_dir():
            continue
        base = len(d.parts)
        kipi_cfg = d == home / ".config/kipi"
        for dp, dn, fn in os.walk(d):
            if Path(dp) != d and (Path(dp) / ".git").exists():
                dn[:] = []  # a clone or worktree copy is not the live gate
                continue
            if kipi_cfg and Path(dp) == d:
                # Only the gate homes (gate-locked, focus-gate, rule-gate, bin, the
                # guards): its other subdirs are run scratch, and a scratch script
                # that names a note is not an enforcer.
                dn[:] = [x for x in dn if GATE_HOME.search(x)]
            # ~/.config/kipi is 5 GB, almost all of it review trees, browser
            # profiles and backups (measured 2026-12-15: the unpruned walk ran
            # past 120 s). Gates sit at most 3 levels down and never in a clone.
            if len(Path(dp).parts) - base >= 3:
                dn[:] = []
            dn[:] = [x for x in dn if x not in SKIP_DIRS and not x.startswith(".")]
            for f in fn:
                if f.endswith(CODE_SUFFIXES):
                    out.setdefault(os.path.realpath(os.path.join(dp, f)), None)
    for p in extra:
        if p.is_file() and p.suffix in CODE_SUFFIXES:
            out.setdefault(os.path.realpath(p), None)
    # Insertion order, not sorted: the skeleton root comes first, so the token
    # index names its copy of a gate before a fork's (brag-fork sorted first).
    return [Path(f) for f in out]


# ------------------------------------------------------- rule-file sections
RULE_ID_LINE = re.compile(r"^Rule-ID:\s*(RULE-\S+)", re.M)
ENFORCED_LINE = re.compile(r"^Enforced by:\s*(.+)$", re.M)


def enforced_rule_ids(files: list[Path], roots: list[Path], home: Path) -> dict:
    """{Rule-ID: (rule file, first existing enforcer)} for every section that
    pairs a Rule-ID line with an Enforced-by line naming a real code file."""
    out: dict = {}
    for f in files:
        text = _read(f)
        for sec in re.split(r"\n(?=#)", text):
            rid = RULE_ID_LINE.search(sec)
            enf = ENFORCED_LINE.search(sec)
            if not rid or not enf:
                continue
            for raw in re.split(r"[,\s]+", enf.group(1)):
                raw = raw.strip("`'\"()")
                if not raw.endswith(CODE_SUFFIXES):
                    continue
                cands = [Path(os.path.expanduser(raw))] if raw.startswith(("~", "/")) else \
                    [f.parent / raw, f.parent.parent / raw, f.parent.parent.parent / raw] + [r / raw for r in roots]
                hit = next((c for c in cands if c.is_file()), None)
                if hit:
                    out.setdefault(rid.group(1), (str(f), str(hit)))
                    break
    return out


SUP_VERB = re.compile(r"\b(?:supersed\w*|reverses|reversed|retires|retired|replaces|overrides|"
                      r"no longer (?:true|applies|holds|valid|current)|stale and loses|is stale|obsolete)\b", re.I)
REVERSAL = re.compile(r"(RULE-\d{4}-\d{2}-\d{2}-[A-Za-z0-9-]+)[^.\n]{0,160}?\b(?:supersedes|reverses|replaces|retires)\b"
                      r"[^.\n]{0,80}?(RULE-\d{4}-\d{2}-\d{2}-[A-Za-z0-9-]+)")
REVERSED_BY = re.compile(r"(RULE-\d{4}-\d{2}-\d{2}-[A-Za-z0-9-]+)[^.\n]{0,40}?\b(?:superseded|reversed|replaced|retired)\s+by\b"
                         r"[^.\n]{0,60}?(RULE-\d{4}-\d{2}-\d{2}-[A-Za-z0-9-]+)")


def reversed_rules(files: list[Path]) -> dict:
    """{old Rule-ID: (new Rule-ID, file)} from 'NEW ... reverses OLD' and
    'OLD ... superseded by NEW' sentences in rule text."""
    out: dict = {}
    for f in files:
        text = _read(f)
        for m in REVERSAL.finditer(text):
            if m.group(1) != m.group(2):
                out.setdefault(m.group(2), (m.group(1), str(f)))
        for m in REVERSED_BY.finditer(text):
            if m.group(1) != m.group(2):
                out.setdefault(m.group(1), (m.group(2), str(f)))
    return out


LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+\.md)\)")


def index_superseded(index_files: list[Path]) -> dict:
    """{realpath of note: (reason, index file)} from MEMORY.md lines that carry
    SUPERSEDED: a link whose label, or whose own text, follows the marker."""
    out: dict = {}
    for f in index_files:
        if f.name != "MEMORY.md":
            continue
        for line in _read(f).splitlines():
            m = re.search(r"\bSUPERSEDED\b", line)
            if not m:
                continue
            tail = line[m.end():]
            rid = re.search(r"RULE-\d{4}-\d{2}-\d{2}-[A-Za-z0-9-]+", tail)
            links = LINK_RE.findall(line)
            for label, target in links:
                named = label.lower() in tail.lower()
                single = len(links) == 1
                if named or single:
                    p = os.path.realpath(f.parent / target)
                    out.setdefault(p, (f"MEMORY.md index marks it SUPERSEDED"
                                       f"{' by ' + rid.group(0) if rid else ''}", str(f)))
    return out


# ---------------------------------------------------------------- the note
_FENCE = re.compile(r"```.*?```", re.S)
_TICKS = re.compile(r"`[^`\n]*`")
_QUOTES = re.compile(r"\"[^\"\n]*\"|“[^”\n]*”|\*[\"“][^\n]*?[\"”]\*")
# Narrow on purpose: "audit", "status" and "done" put a standing Reddit-transport
# rule into HISTORY on the first run (2026-12-15). A word here must name an event.
EVENT_WORDS = re.compile(r"\b(?:shipped|completed?|merged|landed|measured|incident|postmortem|"
                         r"snapshot|as of 20\d\d|census|built 20\d\d|went live)\b", re.I)
IN_NOTE_SUP = re.compile(r"\bSUPERSEDED\b|\bRETIRED\b|\bsuperseded by\b|\breversed by\b|"
                         r"\bno longer (?:true|applies|holds|valid|current)\b", 0)
RULE_REF = re.compile(r"RULE-\d{4}-\d{2}-\d{2}-[A-Za-z0-9-]+")
LINK_REF = re.compile(r"\[\[[^\]]+\]\]")
DATE_REF = re.compile(r"20\d\d-\d\d-\d\d")
REF = re.compile(r"RULE-\d{4}-\d{2}-\d{2}-[A-Za-z0-9-]+|\[\[[^\]]+\]\]|20\d\d-\d\d-\d\d")


def _body(text: str) -> str:
    m = re.match(r"\A---\n.*?\n---\n?", text, re.S)
    return text[m.end():] if m else text


def _front_field(front: str, key: str) -> str:
    m = re.search(rf"^{key}:\s*(.+?)\s*$", front, re.M)
    return m.group(1).strip("'\"") if m else ""


def note_type(front: str) -> str:
    t = _front_field(front, "type")
    if not t:
        m = re.search(r"^\s+type:\s*(\w+)", front, re.M)
        t = m.group(1) if m else ""
    return t or "none"


def rule_words_outside_quotes(text: str, rule_re, description: str = "") -> bool:
    # The description counts: "Never run a DB probe while a job is mid-run" sat
    # only in the frontmatter and the first run called that note HISTORY.
    b = description + "\n" + _body(text)
    b = _FENCE.sub(" ", b)
    b = "\n".join(l for l in b.splitlines() if not l.lstrip().startswith(">"))
    b = _QUOTES.sub(" ", _TICKS.sub(" ", b))
    return bool(rule_re.search(b))


def note_slugs(front: str, path: str) -> list[str]:
    out = [Path(path).stem]
    n = _front_field(front, "name")
    if n:
        out.append(n)
    # A slug shorter than this, or with no separator, matches ordinary words.
    return sorted({s for s in out if len(s) >= 12 and ("-" in s or "_" in s)})


class Corpus:
    def __init__(self, roots, home, note_globs):
        self.rule_files = rule_text_files(roots, home, note_globs)
        self.enforced = enforced_rule_ids(self.rule_files, roots, home)
        self.reversed = reversed_rules(self.rule_files)
        self.index_sup = index_superseded(self.rule_files)
        enforcers = [Path(e) for _, e in self.enforced.values()]
        self.code = code_files(roots, home, enforcers)
        # token -> first code file naming it. One pass over the code, then a dict
        # lookup per note: the per-note scan of every file was O(notes x files).
        self._token_file: dict = {}
        for p in self.code:
            for tok in TOKEN_RE.findall(_read(p)):
                self._token_file.setdefault(tok, str(p))
        self._rule_paras = []
        for f in self.rule_files:
            # A MEMORY.md index is one paragraph of links; one "superseded" in it
            # marked all 666 of its notes (measured 2026-12-15). Its lines are read
            # one at a time by index_superseded instead.
            if f.name == "MEMORY.md":
                continue
            for para in re.split(r"\n\s*\n", _read(f)):
                if SUP_VERB.search(para):
                    rid = REF.search(para)
                    self._rule_paras.append((str(f), para, rid.group(0) if rid and rid.group(0).startswith("RULE") else ""))

    def successor_exists(self, ref: str, own_path: str) -> bool:
        if ref.startswith("RULE-"):
            if getattr(self, "_rule_text", None) is None:
                self._rule_text = "\n".join(_read(f) for f in self.rule_files)
            return ref in self._rule_text
        if ref.startswith("[["):
            name = ref[2:-2].split("|")[0].strip()
            d = Path(own_path).parent
            if (d / f"{name}.md").is_file():
                return True
            return any(re.search(rf"^name:\s*['\"]?{re.escape(name)}['\"]?\s*$", _read(f), re.M)
                       for f in d.glob("*.md") if os.path.realpath(f) != os.path.realpath(own_path))
        return False  # a date names no successor

    def code_naming(self, token: str):
        return self._token_file.get(token)

    def superseded_in_rule_text(self, slugs: list[str], own_path: str):
        own = os.path.realpath(own_path)
        for f, para, rid in self._rule_paras:
            if os.path.realpath(f) == own:
                continue
            for s in slugs:
                if re.search(rf"(?<![\w-]){re.escape(s)}(?![\w-])", para):
                    return f, rid
        return None


# RETIRED PROJECTS (founder ruling 2026-12-16 on a closed client engagement: old, should be gone).
# A note in a retired project's memory folder states no live rule: HISTORY, named by the project
# and the ruling. The list is private (client names never enter this public repo):
# ~/.config/kipi/retired-projects.json, or KIPI_RETIRED_PROJECTS. A missing file retires nothing.
def _retired_list() -> list:
    p = Path(os.environ.get("KIPI_RETIRED_PROJECTS")
             or Path.home() / ".config" / "kipi" / "retired-projects.json")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def retired_project(path: str) -> dict | None:
    low = os.path.realpath(path).lower()
    for r in _retired_list():
        if any(f"/.claude/projects/{s.lower()}" in low for s in r.get("memory_slugs", [])):
            return r
    return None


def classify(path: str, text: str, corpus: Corpus, lint, holders) -> dict | None:
    """One row, or None when the note states no rule (the sweep skips those too)."""
    if not lint.note_states_rule(text):
        return None
    front = lint._front(text)
    row = {"note": os.path.realpath(path), "sha256": lint._sha(text),
           "type": note_type(front), "mtime": os.path.getmtime(path),
           "description": _front_field(front, "description")[:300]}
    if lint.rule_note_verdict(text, holders, path) is None:
        return {**row, "class": "HELD", "evidence": "wired held_by names this note"}
    gone = retired_project(path)
    if gone:
        return {**row, "class": "HISTORY", "evidence": f"retired project {gone['name']}: {gone['ruling']}"}

    # SUPERSEDED: the note says so in its own head, its index says so, a rule
    # file names it next to supersession wording, or the Rule-ID it cites was reversed.
    head = front + "\n" + _body(text)[:400]
    m = IN_NOTE_SUP.search(head)
    if m:
        win = head[m.end():m.end() + 160]
        # A Rule-ID beats a [[link]] beats a date: "SUPERSEDED 2026-12-03 by
        # RULE-X" names RULE-X, not the date that comes first.
        ref = next((r for r in (RULE_REF.search(win), LINK_REF.search(win), DATE_REF.search(win)) if r), None)
        # Review #1241: a bare RETIRED or SUPERSEDED word, or one naming a successor
        # that exists nowhere, dropped a live rule out of the backlog unchecked. The
        # marker counts only when its successor is real: a Rule-ID that some rule
        # file carries, or a [[note]] that exists beside this one.
        if ref and corpus.successor_exists(ref.group(0), path):
            return {**row, "class": "SUPERSEDED", "superseded_by": ref.group(0),
                    "evidence": f"the note's own head says {m.group(0)!r}"}
    hit = corpus.index_sup.get(row["note"])
    if hit:
        return {**row, "class": "SUPERSEDED", "superseded_by": hit[0], "evidence": hit[1]}
    slugs = note_slugs(front, path)
    hit = corpus.superseded_in_rule_text(slugs, path)
    if hit:
        return {**row, "class": "SUPERSEDED", "superseded_by": hit[1] or hit[0],
                "evidence": f"{hit[0]} names this note beside supersession wording"}
    rids = sorted(set(lint.RULE_ID_RE.findall(text)))
    live = [r for r in rids if r not in corpus.reversed]
    if rids and not live:
        new, f = corpus.reversed[rids[0]]
        return {**row, "class": "SUPERSEDED", "superseded_by": new,
                "evidence": f"{rids[0]} reversed by {new} in {f}"}

    # ENFORCED-ELSEWHERE: a Rule-ID the note cites is held by a rule section with
    # a real enforcer, or a code file names the Rule-ID or the note. A test that
    # only proves the ruling's words were delivered is DELIVERED, not held.
    for r in live:
        if r in corpus.enforced:
            rf, enf = corpus.enforced[r]
            if is_delivery_holder(enf):
                return {**row, "class": "DELIVERED", "rule_id": r, "enforcer": enf,
                        "evidence": f"words delivered by {Path(enf).name}; no code checks the act"}
            return {**row, "class": "ENFORCED-ELSEWHERE", "rule_id": r, "rule_file": rf,
                    "enforcer": enf, "evidence": "Rule-ID section with Enforced by"}
    for tok in live + slugs:
        p = corpus.code_naming(tok)
        if not p:
            continue
        if is_delivery_holder(p):
            return {**row, "class": "DELIVERED", "rule_id": tok if tok.startswith("RULE") else "",
                    "enforcer": p,
                    "evidence": f"words delivered by {Path(p).name}; no code checks the act"}
        return {**row, "class": "ENFORCED-ELSEWHERE", "rule_id": tok if tok.startswith("RULE") else "",
                "enforcer": p, "evidence": f"code file names {tok}"}

    # An index note (a topic group of pointers) holds no rule of its own: each
    # rule lives in the note it links to, which is triaged on its own row.
    lines = [l for l in _body(text).splitlines() if l.strip() and not l.lstrip().startswith("#")]
    linked = sum(1 for l in lines if l.lstrip().startswith(("-", "*")) and LINK_RE.search(l))
    if lines and linked / len(lines) >= 0.7:
        return {**row, "class": "HISTORY", "evidence": f"index of {linked} links, no rule of its own"}

    # HISTORY: not a feedback note, and either every rule word sits in quoted or
    # code text, or the description reads as an event or a status.
    if row["type"] != "feedback":
        if not rule_words_outside_quotes(text, lint.NOTE_RULE_RE, row["description"]):
            return {**row, "class": "HISTORY", "evidence": "rule words only inside quotes or code"}
        ev = EVENT_WORDS.search(row["description"] or _front_field(front, "name"))
        if ev and row["type"] == "project":
            return {**row, "class": "HISTORY", "evidence": f"project note describing an event ({ev.group(0)!r})"}
    return {**row, "class": "ACTIVE-UNENFORCED", "evidence": "states a standing rule; no holder found"}


def triage(note_globs: list[str], roots: list[Path], home: Path, repo_root: Path) -> dict:
    lint = _lint()
    holders = lint.Holders(repo_root, user_settings=True)
    corpus = Corpus(roots, home, note_globs)
    files = sorted({f for g in note_globs for f in glob.glob(g) if Path(f).name != "MEMORY.md"})
    rows = []
    for f in files:
        text = _read(f)
        if not text:
            continue
        row = classify(f, text, corpus, lint, holders)
        if row:
            rows.append(row)
    counts = {c: sum(1 for r in rows if r["class"] == c) for c in CLASSES}
    return {"generated": datetime.datetime.now().isoformat(timespec="seconds"),
            "writer": "memory_triage.py", "model_calls": 0, "notes_scanned": len(files),
            "rule_notes": len(rows), "counts": counts, "drop_from_sweep": list(DROP_FROM_SWEEP),
            "notes": rows}


def write_sidecar(data: dict, out: Path) -> None:
    """Atomic replace: the sweep may read while this runs."""
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(out.parent), prefix=".memory-triage.")
    with os.fdopen(fd, "w") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--glob", action="append", help="note glob (repeatable)")
    ap.add_argument("--root", action="append", help="repo root (repeatable; default: registry)")
    ap.add_argument("--home", default=str(Path.home()))
    ap.add_argument("--out", help="sidecar path (default ~/.local/state/kipi/memory-triage.json)")
    ap.add_argument("--top", type=int, default=0, help="print the N most recent ACTIVE-UNENFORCED")
    a = ap.parse_args(argv)
    home = Path(a.home)
    roots = [Path(r) for r in a.root] if a.root else default_roots()
    globs = a.glob or default_note_globs()
    data = triage(globs, roots, home, roots[0])
    out = Path(a.out) if a.out else sidecar_path()
    write_sidecar(data, out)
    c = data["counts"]
    print(f"memory triage: {data['rule_notes']} rule notes of {data['notes_scanned']} scanned, "
          + ", ".join(f"{k} {c[k]}" for k in CLASSES) + f"; model calls 0; wrote {out}")
    if a.top:
        act = sorted((r for r in data["notes"] if r["class"] == "ACTIVE-UNENFORCED"),
                     key=lambda r: -r["mtime"])[:a.top]
        for r in act:
            print(f"  {datetime.date.fromtimestamp(r['mtime'])} {Path(r['note']).name}: {r['description'][:110]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
