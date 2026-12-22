#!/usr/bin/env python3
"""improve-ground-gate: before a NEW script, hook or gate file is created, ask
improve_ground.py whether the thing already exists. Pairs with the `improve`
skill (plugins/kipi-core/skills/improve), whose deterministic half it runs.

WHY (founder, 2026-11-26, verbatim): "I dont want just a memory note - it needs
a hook." and "improve_ground.py must be wired to run on its own before new
scripts or gates get built". Scar: PRs #885 to #888 built a parallel 45% plan
gate in ~6 hours and 7 review rounds while `~/.config/kipi/fleet-plan-billing-
until` and usage-pacer `cap_pct` already did it (reverted in #889, ASK-5797).
The guard before this hook was a memory note, which nothing reads at the
moment a file is created. ASK-5804.

Contract (PreToolUse, matcher Write):
  - fires only on a Write whose target does NOT exist yet, under
    q-system/.q-system/scripts/, plugins/<group>/hooks/, plugins/<group>/scripts/,
    or ~/.config/kipi/ (its top level, or a <dir>/hooks/ or <dir>/scripts/ under
    it). Edits and overwrites fast-exit 0.
  - out of scope: test files (a test's docstring describes the thing it tests,
    which by definition exists), and scratch space: $TMPDIR, and
    ~/.config/kipi/review-trees|review-scratch. PR #892 round 1: the review
    harness points TMPDIR at ~/.config/kipi/review-scratch, and a whole-subtree
    scope blocked a reviewer's one-line repro file.
  - it grounds BOTH the session's active ticket (.claude/state/active-issue.json,
    the store prd-os and kipi-dsse both write; its spec's title) AND the new
    file's docstring or leading comment block, each separately. PR #892 round 1:
    `ticket or docstring` let a ticket title replace the file, so an exact
    duplicate passed for the whole life of a ticketed run, which is the scar.
  - it blocks (exit 2) only when an `already-built` verdict cites an existing
    CODE file (a script or hook), and names that file. A verdict that cites only
    a lesson or a memory/markdown file prints one advisory line and exits 0.
    Measured 2026-11-26: over 55 real scripts from the last 60 commits, 10 got
    `already-built`, and every lesson-only cite among them was a HOW lesson near
    the theme, not a duplicate implementation (ASK-5805 owns improve_ground's
    precision). A gate that blocks 18% of honest new files gets stamped with its
    skip marker everywhere, which turns it off without anyone deciding to.
    What can block today is therefore improve_ground's KNOWN_BUILT table only
    (lesson cites are all .md): a duplicate of a script not named there passes.
    Widening that table is improve_ground's job (ASK-5805), not this hook's.
  - any other verdict, no text to ground, improve_ground missing, failing,
    unparseable or over its time budget -> exit 0 with one stderr line saying it
    did not check. A gate that cannot run must not block every new file; the
    fail-open is deliberate and named.
  - `improve-ground-skip` anywhere in the content bypasses it for that file.

Timing: improve_ground measured 0.55 to 1.08s per run on 2026-11-26; the full
hook 0.64 to 0.69s. Up to two runs share TOTAL_BUDGET (7s) and the hook is wired
at timeout 10: a hook that overruns its timeout is killed and its exit 2 is
DISCARDED (fable-escalation.md, measured 2026-08-03), so the budget must stay
inside the wired timeout.

HONEST BOUNDARY: it sees the Write tool only. A file created by Bash (cat >,
cp, a generator) is invisible to it. With no ticket active it grounds only the
file's own header, so a file whose header does not say what it does grounds
nothing. A file format with no comment syntax (JSON) cannot carry the skip
marker.

exit 0 = pass, exit 2 = block. stdlib only.
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

SKIP_MARKER = "improve-ground-skip"
TOTAL_BUDGET = 7.0
MAX_IDEA_CHARS = 1200
IMPROVE_REL = "plugins/kipi-core/skills/improve/scripts/improve_ground.py"
CODE_SUFFIXES = {".py", ".sh", ".js", ".mjs", ".ts", ".rb", ".pl", ".plist"}
# A path segment match, so worktrees (~/projects/kipi-wt-N/...) and instances
# are covered the same as the main checkout.
SCOPE_PATTERNS = (
    re.compile(r"/q-system/\.q-system/scripts/"),
    re.compile(r"/plugins/[^/]+/(hooks|scripts)/"),
)
CONFIG_SUBDIR = re.compile(r"^[^/]+/(hooks|scripts)/")
# Review trees are repo copies a reviewer writes repros into; review-scratch is
# the review harness's TMPDIR (pr-review-agent.sh). Fleet worktrees under
# ~/.config/kipi/worktrees/ are NOT scratch: real lanes build there.
CONFIG_SCRATCH = ("review-trees", "review-scratch")
TEST_NAME = re.compile(r"^(test[_-]|.*_test\.py$|conftest\.py$)")
LESSON_KEY = re.compile(r"\[learned-lesson:[0-9a-f]{6,}\]", re.I)
HELD_BY_LINE = re.compile(r"^\s*held_by:\s*`?([^\s`,;)]+)", re.I | re.M)
NEGATIVE_CLAIM = re.compile(r"mutant|negative|control|goes red|turns? [\w ]{0,40}red|red on|can fail|caught",
                            re.I)
SPEND_TERMS = frozenset("spend spends budget budgets cost costs credit credits billing usage token tokens money dollar dollars allowance paid pay".split())
CAP_TERMS = frozenset("cap caps ceiling ceilings limit limits pause gate gates hold holds admit admits admission stop stops block".split())
CAP_REMOVAL_TERMS = frozenset(
    "remove removed removing delete deleted deleting eliminate eliminated eliminating "
    "drop dropped dropping lift lifted lifting retire retired retiring".split()
)
# A spend ruling is about work admission: it needs the work unit as well as a
# spend word and a cap word. "Credit" in a publishing lesson and "test budget"
# in a sizing lesson are not the token-spend gate RULE-2026-11-13-A forbids.
# Name the canonical lesson's plural "runs" explicitly: the work-unit gate must
# not depend on the tokenizer's stemming to recognize the work being admitted.
WORK_TERMS = frozenset("run runs worker work dispatch job agent session fleet build token ticket issue pr queue".split())
STOP_WORDS = frozenset("""
a an the and or but if then else for to of in on at by with from as is are was were be been being
it its this that these those not no never every any all can could should would will may might
must do does did done have has had having about into over under after before between within
when while per via so such than too very just more most other some only own same now i you he
she we they them his her our your their what proof limit matters worth copying copied copy wholly
lesson lessons learned ticket tickets outcome builder names change recon files file check done
blast radius doing owner consumer action energy time est deep focus definition ready
""".split())


def note(msg: str) -> None:
    print(f"improve-ground-gate: {msg}", file=sys.stderr)


def _resolved(path: str) -> str:
    return str(Path(os.path.expanduser(path)).resolve())


def _under(path: str, root: str) -> bool:
    return path.startswith(root.rstrip("/") + "/")


def _is_excluded(p: str, config_root: str) -> bool:
    """Scratch space: never a place a new switch or gate gets built."""
    if TEST_NAME.match(Path(p).name):
        return True
    tmp = os.environ.get("TMPDIR")
    if tmp and _under(p, _resolved(tmp)):
        return True
    return any(_under(p, f"{config_root}/{d}") for d in CONFIG_SCRATCH)


def _is_config_switch(p: str, config_root: str) -> bool:
    """A file at the top of ~/.config/kipi, or in its <dir>/hooks|scripts/."""
    if not _under(p, config_root):
        return False
    rel = p[len(config_root) + 1:]
    return "/" not in rel or bool(CONFIG_SUBDIR.match(rel))


def is_in_scope(file_path: str) -> bool:
    """Excluded first, then a UNION of the two included shapes. PR #892 round 2:
    an early return for ~/.config/kipi paths skipped SCOPE_PATTERNS, so a repo
    script created in a fleet worktree under ~/.config/kipi/worktrees/ passed
    silently. Neither shape may decide alone that a path is out."""
    p = _resolved(file_path)
    config_root = _resolved("~/.config/kipi")
    if _is_excluded(p, config_root):
        return False
    return _is_config_switch(p, config_root) or any(rx.search(p) for rx in SCOPE_PATTERNS)


def header_text(content: str) -> str:
    """The module docstring, else the leading comment block (shebang skipped)."""
    m = re.match(r'\s*(?:#![^\n]*\n)?(?:\s*#[^\n]*\n)*\s*[rRuU]?("""|\'\'\')(.*?)\1',
                 content, re.S)
    if m and m.group(2).strip():
        return m.group(2).strip()
    lines = []
    for line in content.splitlines():
        s = line.strip()
        if s.startswith("#!") and not lines:
            continue
        if s.startswith("#") or s.startswith("//"):
            lines.append(s.lstrip("#/ ").strip())
            continue
        if s == "" and not lines:
            continue
        break
    return " ".join(x for x in lines if x).strip()


def active_ticket_text(repo: Path) -> str:
    """Title of the active prd-os/kipi-dsse issue, or '' when none is active."""
    try:
        state = json.loads((repo / ".claude/state/active-issue.json").read_text())
    except (OSError, ValueError):
        return ""
    if not isinstance(state, dict) or not state.get("issue_id") or not state.get("spec_path"):
        return ""
    try:
        spec = (repo / state["spec_path"]).read_text()
    except OSError:
        return ""
    m = re.search(r"^title:\s*(.+)$", spec, re.M)
    return m.group(1).strip().strip("'\"") if m else ""


def run_ground(script: Path, idea: str, budget: float):
    """(verdict, cites) or (None, why-it-did-not-check)."""
    if not script.is_file():
        return None, f"improve_ground.py not found at {script}"
    if budget <= 0.5:
        return None, f"no time left in the {TOTAL_BUDGET}s budget"
    try:
        proc = subprocess.run([sys.executable, str(script), "--target", "script", idea[:MAX_IDEA_CHARS]],
                              capture_output=True, text=True, timeout=budget)
    except subprocess.TimeoutExpired:
        return None, f"improve_ground.py took over {budget:.1f}s"
    except OSError as exc:
        return None, f"improve_ground.py did not start: {exc}"
    try:
        out = json.loads(proc.stdout)
    except ValueError:
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or ["no output"]
        return None, f"improve_ground.py exit {proc.returncode}: {tail[0][:200]}"
    return out.get("verdict"), out.get("cites") or []


def _display(cite: str, roots: list) -> str:
    """A cite as a repo-relative path, so the message never carries one tree's
    absolute path into the next agent's instruction (PR #892 round 1)."""
    p = Path(cite)
    for root in roots:
        try:
            return str(p.resolve().relative_to(root.resolve()))
        except (ValueError, OSError):
            continue
    return cite


def code_cites(cites: list, roots: list) -> list:
    """The cites that name an existing script or hook, never a lesson or a .md."""
    found = []
    for cite in cites:
        # A ~ cite names a file outside the repo (improve_ground KNOWN_BUILT, ASK-5805).
        p = Path(os.path.expanduser(cite))
        candidates = [p] if p.is_absolute() else [r / p for r in roots]
        if p.suffix in CODE_SUFFIXES and any(c.is_file() for c in candidates):
            found.append(_display(str(cite), roots))
    return found


def _ideas(repo: Path, content: str) -> list:
    pairs = [("active ticket", active_ticket_text(repo)), ("file header", header_text(content))]
    return [(src, text) for src, text in pairs if text]


def decide(payload: dict, repo: Path, script: Path) -> int:
    if payload.get("tool_name") != "Write":
        return 0
    tool_input = payload.get("tool_input") or {}
    file_path = tool_input.get("file_path") or ""
    content = tool_input.get("content") or ""
    if not file_path or Path(file_path).expanduser().exists() or not is_in_scope(file_path):
        return 0
    if SKIP_MARKER in content:
        return 0
    ideas = _ideas(repo, content)
    if not ideas:
        note(f"did not check {file_path}: no active ticket and no docstring or header comment")
        return 0
    parents = script.resolve().parents
    roots = [repo] + ([parents[5]] if len(parents) > 5 else [])
    deadline = time.monotonic() + TOTAL_BUDGET
    for source, idea in ideas:
        verdict, detail = run_ground(script, idea, deadline - time.monotonic())
        if verdict is None:
            note(f"did not check {file_path} ({source}): {detail}")
            continue
        if verdict != "already-built":
            continue
        built = code_cites(detail, roots)
        if not built:
            shown = ", ".join(_display(str(c), roots) for c in detail) or "(no cite)"
            note(f"advisory, not blocking: the {source} is near {shown}; read it before building")
            continue
        print(f"improve-ground-gate: BLOCKED new file {file_path}\n"
              f"improve_ground.py says this is already built: {', '.join(built)}\n"
              f"Grounded on the {source}: {idea[:200]}\n"
              f"Open the cited file and extend it. If this file is truly new, "
              f"add the marker `{SKIP_MARKER}` with a one-line reason.", file=sys.stderr)
        return 2
    return 0


def _lesson_files(repo: Path) -> list:
    try:
        p = subprocess.run(["git", "-C", str(repo), "ls-files"], capture_output=True,
                           text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return p.stdout.splitlines() if p.returncode == 0 else []


def _stem(word: str) -> str:
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def _words(text: str) -> list:
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text or "")
    return [_stem(w) for w in re.findall(r"[a-z][a-z0-9]+", text.lower())]


def _semantic_text(text: str) -> str:
    head = (text or "").split("\n## Definition of Ready", 1)[0].split("\n+++", 1)[0]
    return LESSON_KEY.sub(" ", head)


def _query_terms(text: str) -> dict:
    semantic = _semantic_text(text)
    out = {}
    for word in _words(semantic):
        if word in STOP_WORDS or word.isdigit() or len(word) < 3:
            continue
        out[word] = out.get(word, 0) + 1
    title = semantic.split("\n", 1)[0]
    for word in _words(title):
        if word in STOP_WORDS or word.isdigit() or len(word) < 3:
            continue
        out[word] = out.get(word, 0) + 3
    if "pull" in out or "request" in out:
        out["pr"] = max(out.get("pr", 0), 2)
        out["prs"] = max(out.get("prs", 0), 2)
    return out


def _proper_terms(text: str) -> set:
    """Capitalized title words: a tool or product name, not behavior the holder
    must contain. "Lesson:" itself is a label, not a proper name."""
    title = _semantic_text(text).split("\n", 1)[0]
    title = re.sub(r"^\s*lesson\s*:\s*", "", title, flags=re.I)
    return {_stem(w.lower()) for w in re.findall(r"[A-Za-z][A-Za-z0-9]+", title)
            if w[0].isupper()}


def _required_terms(text: str, df: dict, total: int) -> set:
    """The distinctive terms a holder must itself contain to hold this lesson.

    Rare terms are the lesson's identifying vocabulary. A shared common word
    (or a squared-IDF score built from one) does not show a test holds the
    lesson. Proper names may be absent: code that copies a tool's behavior need
    not name the tool.
    """
    terms = _query_terms(text)
    ceiling = max(20, int(total * 0.08))
    proper = _proper_terms(text)
    return {t for t in terms if df.get(t, 0) <= ceiling
            and (t not in proper or df.get(t, 0) == 0)}


def _is_test_path(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return ("/test/" in rel or "/tests/" in rel or rel.startswith(("test/", "tests/"))
            or bool(TEST_NAME.match(name)))


def _searchable_file(rel: str) -> bool:
    if not rel.endswith((".py", ".sh")):
        return False
    if "/fixtures/" in rel or rel.startswith(".review-tmp"):
        return False
    return True


def _corpus(repo: Path, files: list) -> tuple:
    docs, df = {}, {}
    for rel in files:
        if not _searchable_file(rel):
            continue
        try:
            body = (repo / rel).read_text(errors="replace")
        except OSError:
            continue
        tokens = set(_words(body)) | set(_words(rel.rsplit("/", 1)[-1]))
        docs[rel] = tokens
        for token in tokens:
            df[token] = df.get(token, 0) + 1
    return docs, df


def _score(terms: dict, tokens: set, df: dict, total: int) -> float:
    score = 0.0
    for term, weight in terms.items():
        if term in tokens:
            idf = math.log((total + 1) / (df.get(term, 0) + 1)) + 1
            score += weight * idf * idf
    return score


def _negative_excerpt(body: str) -> str:
    m = NEGATIVE_CLAIM.search(body or "")
    if not m:
        return ""
    start = body.rfind("\n", 0, m.start()) + 1
    end = body.find("\n", m.end())
    return " ".join(body[start:end if end >= 0 else len(body)].split())[:180]


def _target_for_holder(repo: Path, files: list, holder: str) -> str:
    """The code file the test names. A holder that names no code cannot show it
    exercises the target, so there is no lexical fallback to a plausible file."""
    try:
        body = (repo / holder).read_text(errors="replace")
    except OSError:
        body = ""
    counts = []
    for rel in files:
        if not _searchable_file(rel) or _is_test_path(rel):
            continue
        name = rel.rsplit("/", 1)[-1]
        hits = len(re.findall(re.escape(name), body))
        if hits:
            counts.append((hits, rel))
    return max(counts)[1] if counts else ""


def _scope_target(repo: Path, files: list, holder: str, terms: dict, df: dict) -> str:
    """The target a build should start from. Unlike a holder, a build may use
    the best lexical code match; it is a starting point, not a close."""
    named = _target_for_holder(repo, files, holder)
    if named:
        return named
    scored = []
    for rel in files:
        if not _searchable_file(rel) or _is_test_path(rel):
            continue
        try:
            tokens = set(_words((repo / rel).read_text(errors="replace")))
        except OSError:
            continue
        score = _score(terms, tokens, df, len(files))
        if score:
            scored.append((score, rel))
    return max(scored)[1] if scored else ""


def _normal_title(title: str) -> str:
    return " ".join(str(title or "").split()).strip().strip("'\"").casefold()


def _lesson_title(text: str) -> str:
    head = _semantic_text(text).split("\n", 1)[0]
    head = re.sub(r"^\s*lesson\s*:\s*", "", head, flags=re.I)
    return _normal_title(head)


def _lesson_cards(repo: Path, files: list, text: str) -> list:
    """Published lesson files whose frontmatter title is exactly this ticket's.

    A title match alone never closes a lesson: it is how the file is found.
    The close comes only from that file's explicit `held_by` linkage, the same
    field lessons-validator.py enforces. A lexical score cannot invent it.
    """
    want = _lesson_title(text)
    if not want:
        return []
    cards = []
    for rel in files:
        if not rel.startswith("q-system/lessons/") or not rel.endswith(".md"):
            continue
        try:
            body = (repo / rel).read_text(errors="replace")
        except OSError:
            continue
        if not body.startswith("---"):
            continue
        parts = body.split("---", 2)
        if len(parts) < 3:
            continue
        frontmatter = parts[1]
        title = re.search(r"^title:\s*(.+?)\s*$", frontmatter, re.M)
        if not title or _normal_title(title.group(1)) != want:
            continue
        lesson_id = re.search(r"^id:\s*(\S+)\s*$", frontmatter, re.M)
        held_by = re.search(r"^held_by:\s*([^\s`]+)", frontmatter, re.M)
        cards.append({
            "path": rel,
            "id": lesson_id.group(1).strip() if lesson_id else "",
            "held_by": held_by.group(1).strip().strip("'\"") if held_by else "",
        })
    return cards


def _explicit_holder(repo: Path, files: list, card: dict) -> tuple | None:
    """The holder a published lesson names, if it is provable.

    The lesson file must carry an id and held_by, the holder must be a tracked
    test, and the test must contain the lesson id, name its target code, and
    carry a negative case or mutant. This is the evidence the lexical score
    could not fabricate; the worker re-runs the test before closing.
    """
    held = card.get("held_by") or ""
    lesson_id = card.get("id") or ""
    if not held or not lesson_id or held not in files or not _is_test_path(held):
        return None
    try:
        body = (repo / held).read_text(errors="replace")
    except OSError:
        return None
    if lesson_id not in body:
        return None
    negative = _negative_excerpt(body)
    if not negative:
        return None
    target = _target_for_holder(repo, files, held)
    if not target:
        return None
    return held, negative, target


def _find_holder(repo: Path, files: list, text: str) -> tuple | None:
    """A build-scope candidate only, never an already-done holder.

    Lexical similarity may start a build, but it cannot close a lesson: a real
    487-lesson audit named an unrelated green test for 165 of them, and a green
    test proves nothing about the lesson it was not written for. The already-done
    path is _explicit_holder, reading the lesson file's own held_by linkage.
    """
    docs, df = _corpus(repo, files)
    total = max(len(docs), 1)
    terms = _query_terms(text)
    ceiling = max(20, int(total * 0.08))
    rare = {t: w for t, w in terms.items() if df.get(t, 0) <= ceiling}
    if not rare:
        return None
    scored = []
    for rel, tokens in docs.items():
        if rel == "q-system/.q-system/tests/test_improve_ground_gate.py":
            continue
        if not _is_test_path(rel):
            continue
        path_tokens = set(_words(rel.rsplit("/", 1)[-1]))
        score = _score(rare, tokens, df, total) + 4 * _score(rare, path_tokens, df, total)
        floor = min(50.0, max(15.0, total * 0.035))
        if score >= floor:
            scored.append((score, rel))
    for _, rel in sorted(scored, reverse=True)[:12]:
        try:
            body = (repo / rel).read_text(errors="replace")
        except OSError:
            continue
        target = _scope_target(repo, files, rel, terms, df)
        if not target:
            continue
        return rel, _negative_excerpt(body), target
    return None


def _rule_for_spend_lesson(repo: Path, text: str) -> dict | None:
    title = _semantic_text(text).split("\n", 1)[0]
    title = re.sub(r"^\s*lesson\s*:\s*", "", title, flags=re.I)
    query = set(_words(title))
    if query & CAP_REMOVAL_TERMS:
        return None
    if not (query & SPEND_TERMS and query & CAP_TERMS and query & WORK_TERMS):
        return None
    path = repo / "q-system/canonical/decisions.md"
    try:
        body = path.read_text(errors="replace")
    except OSError:
        return None
    expanded = query | (SPEND_TERMS if query & SPEND_TERMS else set()) | (CAP_TERMS if query & CAP_TERMS else set())
    matches = list(re.finditer(r"^### (RULE-[A-Z0-9-]+):\s*(.+)$", body, re.M))
    best = None
    for i, match in enumerate(matches):
        heading = set(_words(match.group(2)))
        if not (heading & SPEND_TERMS and heading & CAP_TERMS):
            continue
        score = sum(1 for token in heading if token in expanded)
        score += 2 * bool(heading & SPEND_TERMS) + bool(heading & CAP_TERMS)
        if best is None or score > best[0]:
            end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
            best = (score, match.group(1), body[match.end():end])
    if not best:
        return None
    _, rule, section = best
    for line in section.splitlines():
        if not re.search(r"held by|test", line, re.I):
            continue
        for candidate in re.findall(r"`([^`]+)`", line):
            candidate = candidate.strip()
            if _is_test_path(candidate) and (repo / candidate).is_file():
                try:
                    raw = (repo / candidate).read_text(errors="replace")
                except OSError:
                    continue
                return {"rule": rule, "test": candidate, "negative": _negative_excerpt(raw)}
    return None


def is_lesson(text: str) -> bool:
    return bool(LESSON_KEY.search((text or "").split("\n", 1)[0]))


def lesson_step0(text: str, repo: Path, issue: str = "") -> dict:
    """Name the target and check for a lesson ticket, or leave it to build.

    An already-done holder is the published lesson file's explicit held_by
    linkage, never a lexical score: the test must contain the lesson id, name
    its target code, and carry a negative case or mutant, and the worker
    re-runs it before closing. A spend lesson whose behavior a canonical
    ruling forbids returns the won't-fix exit only when the title names a work
    unit, a spend term and a cap term. An unheld lesson builds only with a
    named target and check; with neither, it is not dispatched.
    """
    repo = Path(repo)
    who = issue or "the lesson ticket"
    if not is_lesson(text):
        return {"decision": "not-a-lesson", "checked": False, "target": "", "test": "",
                "held_by": "", "rule": "", "evidence": "",
                "line": f"step 0 {who}: not a learned-lesson ticket"}
    rule = _rule_for_spend_lesson(repo, text)
    if rule:
        evidence = (f"won't-fix: {rule['rule']} already rules this out; "
                    f"{rule['test']} holds that ruling. No build.\n"
                    f"rule: {rule['rule']}\ntest: {rule['test']}\n")
        return {"decision": "won't-fix", "checked": True, "target": "q-system/canonical/decisions.md",
                "test": rule["test"], "held_by": rule["test"], "rule": rule["rule"],
                "negative": rule["negative"], "evidence": evidence,
                "line": f"step 0 {who}: won't-fix, {rule['rule']} and {rule['test']} hold it"}
    files = _lesson_files(repo)
    cards = _lesson_cards(repo, files, text) if files else []
    for card in cards:
        found = _explicit_holder(repo, files, card)
        if not found:
            continue
        holder, negative, target = found
        evidence = (f"held_by: {holder}\ntarget: {target}\n"
                    f"negative: {negative}\n"
                    f"Lesson file {card['path']} names this holder; step 0 read it before any build.\n")
        return {"decision": "already-done", "checked": True, "target": target, "test": holder,
                "held_by": holder, "rule": "", "negative": negative, "evidence": evidence,
                "line": f"step 0 {who}: already done, held_by {holder}"}
    scope = _find_holder(repo, files, text) if files else None
    if scope:
        test, _, target = scope
        evidence = (f"target: {target}\ntest: {test}\n"
                    "Step 0 named the code and the check before any build. "
                    "No existing test with a negative case was established as the holder, "
                    "so the build must make the named check prove the lesson.\n")
        return {"decision": "build", "checked": True, "target": target, "test": test,
                "held_by": "", "rule": "", "negative": "", "evidence": evidence,
                "line": f"step 0 {who}: build, target {target}, check {test}"}
    return {"decision": "needs-scope", "checked": True, "target": "", "test": "",
            "held_by": "", "rule": "", "negative": "", "evidence": "",
            "line": f"step 0 {who}: not dispatched, no code and check could be named from this repo"}


def _resolve_tracked(rel: str, tree: Path, files: list) -> str | None:
    raw = rel.strip().strip("`")
    if raw.startswith(str(tree) + "/"):
        raw = raw[len(str(tree)) + 1:]
    raw = raw.lstrip("./")
    if raw in files:
        return raw
    if "/" not in raw:
        hits = [f for f in files if f.rsplit("/", 1)[-1] == raw]
        return hits[0] if len(hits) == 1 else None
    return None


def _holder_command(tree: Path, rel: str) -> list:
    if rel.endswith(".sh"):
        return ["bash", rel]
    try:
        body = (tree / rel).read_text(errors="replace")
    except OSError:
        body = ""
    if re.search(r"^\s*def test_", body, re.M):
        return [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", rel]
    return [sys.executable, rel]


def _run_holder(tree: Path, rel: str) -> tuple:
    timeout = 300.0
    try:
        timeout = float(os.environ.get("KIPI_LESSON_HELD_TIMEOUT", "300"))
    except ValueError:
        pass
    keep = {"PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "USER", "LOGNAME", "SHELL", "TERM"}
    env = {k: v for k, v in os.environ.items() if k in keep}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        p = subprocess.run(_holder_command(tree, rel), cwd=tree, capture_output=True, text=True,
                           timeout=timeout, env=env, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout:.0f}s"
    except OSError as exc:
        return 127, f"did not start: {exc}"
    tail = (p.stdout + p.stderr).strip().splitlines()[-3:]
    return p.returncode, " | ".join(tail)[-400:]


def check_held_evidence(tree: Path, evidence: str) -> tuple:
    """(exit, proof). No held_by line is the ordinary already-done path.

    A held_by line is a claim: the test must be tracked, the evidence must name
    a negative case or mutant, and the worker runs the test itself.
    """
    match = HELD_BY_LINE.search(evidence or "")
    if not match:
        return 0, ""
    tree = Path(tree).resolve()
    files = _lesson_files(tree)
    rel = _resolve_tracked(match.group(1), tree, files)
    if not rel:
        return 1, (f"already-done refused: held_by names {match.group(1)}, which is not a tracked "
                   "test in the issue tree")
    negative = NEGATIVE_CLAIM.search(evidence or "")
    if not negative:
        return 1, (f"already-done refused: held_by names {rel} but the evidence names no negative "
                   "case or mutant; a test that cannot say no does not hold a lesson")
    rc, tail = _run_holder(tree, rel)
    cmd = " ".join(["python3" if part == sys.executable else part
                    for part in _holder_command(tree, rel)])
    if rc != 0:
        return 1, f"already-done refused: held_by {rel} exited {rc}: {tail[-160:]}"
    proof = (f"Held check (ASK-7701), re-run by the worker in the issue tree: `{cmd}` exit 0. "
             f"Output tail: {tail}. Negative case, as the run reported it: "
             f"...{evidence[max(0, negative.start() - 60):negative.end() + 60]}...")
    return 0, proof


def _arg(args: list, flag: str, default: str = "") -> str:
    if flag in args:
        i = args.index(flag)
        if i + 1 < len(args):
            return args[i + 1]
    return default


def main() -> int:
    args = sys.argv[1:]
    if args and args[0] == "--lesson-step0":
        repo = Path(_arg(args, "--repo", os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()))
        out = lesson_step0(sys.stdin.read(), repo, _arg(args, "--issue"))
        print(json.dumps(out))
        return 0
    if args and args[0] == "--already-done-held":
        tree = Path(_arg(args, "--tree", os.getcwd()))
        evidence_file = _arg(args, "--evidence-file")
        try:
            evidence = Path(evidence_file).read_text(errors="replace")
        except OSError as exc:
            print(f"already-done refused: cannot read the evidence: {exc}")
            return 1
        try:
            rc, line = check_held_evidence(tree, evidence)
        except Exception as exc:  # noqa: BLE001 - refuse on a crash, never close
            rc, line = 1, f"already-done refused: the held check crashed: {type(exc).__name__}: {exc}"
        if line:
            print(line)
        return rc
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    repo = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    script = Path(os.environ.get("KIPI_IMPROVE_GROUND") or repo / IMPROVE_REL)
    try:
        return decide(payload if isinstance(payload, dict) else {}, repo, script)
    except Exception as exc:  # noqa: BLE001 - a crashing gate must not block every new file
        note(f"did not check: internal error {type(exc).__name__}: {exc}")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())