#!/usr/bin/env python3
"""lessons-distill: autonomously turn every instance's new learnings into fleet-wide lessons.

Founder model (2026-06-30, inverts the prior PRD): EVERY learning is shareable to ALL instances;
de-identify by SCRUBBING client data, not by requiring recurrence. Fully autonomous — no human queue.

Intake (see new_sources): documented failures (each instance's q-system/output/rca/*.md)
AND non-failure learnings (q-system/output/learnings/*.md -- a lesson from a build, a
near-miss, or a self-caught error that never produced an RCA). Both feed one pipeline.

Per new learning:
  1. DISTILL it into a HOW-only lesson via `claude -p` (drop all WHAT / specifics).
  2. GATE (fail-closed, lessons_scrub): find client-data signals; scrub them; a lesson PUBLISHES only
     if the scrubbed text is deterministically clean AND an LLM semantic pass confirms no residual
     real entity. Anything the gate can't clear is HELD (written to the held dir), never published.
  3. PUBLISH clean lessons to q-system/lessons/<id>.md (frontmatter {id,kind,title,date,prose_accepted}); the rail
     fans them read-only to every instance on the next `kipi update`.
  4. LEDGER every source so each learning is processed once (idempotent daily runs); a published
     row also names the lesson_id it became, so each lesson traces to its source.

Emits a JSON summary (published / held / scanned) for the daily heartbeat to Slack.

Test hooks: --distilled-file (inject distillations, skip claude), --test-verify {real,clean,held}.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import os as _kr_os, sys as _kr_sys
# Tests load scripts by file path, where the scripts dir is not on sys.path.
_kr_sys.path.insert(0, _kr_os.path.dirname(_kr_os.path.abspath(__file__)))
try:
    import kipi_registry  # ASK-2860: one resolver for the live registry
except ImportError:
    # A script copied ALONE (the mutation fixtures do this) has no resolver beside
    # it. A stub that finds nothing keeps the old root-path default working there.
    class kipi_registry:  # noqa: N801
        resolve = staticmethod(lambda root=None: None)
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

# Background `claude -p` goes through the lean-call contract (empty cwd, no
# settings, no tools unless declared). RCA 2026-10-06 root cause #3.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lean_call  # noqa: E402
import fleet_door  # noqa: E402  (ASK-4311: billed to a fleet API key)

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("lessons_scrub", SCRIPTS / "lessons_scrub.py")
scrub_mod = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(scrub_mod)


def load_intake(registry_path):
    """(live (name, path) pairs, count of dead paths skipped).

    THE INTAKE LIST (ASK-3403). It read only `instances[]`, so the skeleton's own RCAs and
    learnings (the `skeleton` key) and any repo outside the registry (chief) were never
    distilled, and 8 of 20 registered paths did not exist and vanished without a count.
    Sources: `instances[]`, the `skeleton` entry, and `learning_sources[]` for live repos
    that are not instances. A path that is not a directory is skipped and counted.
    """
    data = json.loads(Path(registry_path).read_text())
    entries = [e for e in data.get("instances", [])
               if not str(e.get("status", "")).startswith("merged")]
    if isinstance(data.get("skeleton"), dict):
        entries.append({"name": "skeleton", **data["skeleton"]})
    entries += data.get("learning_sources", [])
    live, dead, seen = [], 0, set()
    for e in entries:
        path = str(e.get("path", ""))
        if path in seen:
            continue
        seen.add(path)
        if Path(path).is_dir():
            live.append((e.get("name") or Path(path).name, path))
        else:
            dead += 1
    if dead:
        print(f"lessons-distill: skipped {dead} dead intake path(s)", file=sys.stderr)
    return live, dead


def load_instances(registry_path):
    return load_intake(registry_path)[0]


def new_rcas(instances, ledger):
    """Yield (instance, path, source_hash, text) for RCAs not yet in the ledger."""
    for name, path in instances:
        rca_dir = Path(path) / "q-system" / "output" / "rca"
        if not rca_dir.is_dir():
            continue
        for rca in sorted(rca_dir.glob("*.md")):
            if rca.name.lower() == "readme.md":
                continue
            text = rca.read_text(errors="ignore")
            h = hashlib.sha1(text.encode()).hexdigest()[:16]
            if h not in ledger:
                yield name, str(rca), h, text


def new_learnings(instances, ledger):
    """Yield (instance, path, source_hash, text) for learning notes not yet ledgered.

    Mirror of new_rcas for NON-failure learnings -- a lesson from a build, a
    near-miss, or a self-caught error that never became an RCA. Same tuple shape,
    so the distill/scrub/publish/ledger flow treats it identically. Drop notes with
    lesson-note.sh; q-system/output/ is instance-protected, so they survive updates.
    """
    for name, path in instances:
        learn_dir = Path(path) / "q-system" / "output" / "learnings"
        if not learn_dir.is_dir():
            continue
        for note in sorted(learn_dir.glob("*.md")):
            if note.name.lower() == "readme.md":
                continue
            text = note.read_text(errors="ignore")
            h = hashlib.sha1(text.encode()).hexdigest()[:16]
            if h not in ledger:
                yield name, str(note), h, text


def public_instance_label(name):
    """The instance as a ledger row may name it: one constant, for every instance.

    THE LEDGER SHIPS IN A PUBLIC REPO (ASK-2736, ASK-2058). Its rows used to carry
    the raw instance name, and instance names include client engagements; the
    ASK-2058 scrub relabelled 119 rows by hand and this writer would have put a
    real name back in every new row.

    Not a hash (codex, PR #551 round 2): an unsalted sha1 prefix of a name is
    reversed by hashing a candidate list, and a stable per-instance label lets
    rows be grouped by client. Nothing reads the field, so a constant costs
    nothing. `name` stays in the signature so the call site keeps saying which
    value is being withheld.
    """
    return "redacted"


def count_candidates(instances):
    """How many source notes (RCAs + learnings) exist at intake, ledgered or not.

    ASK-3516. `scanned` counts only NEW un-ledgered sources, which is zero on a
    normal quiet night, so it cannot feed the starvation alarm (PR #572 review).
    This counts what the distiller COULD read, so it is zero only when the intake
    itself is empty or its dirs are gone. File names only, no reads: it runs on
    every nightly pass and the same two globs as new_rcas/new_learnings.
    """
    n = 0
    for _name, path in instances:
        for sub in ("rca", "learnings"):
            d = Path(path) / "q-system" / "output" / sub
            if d.is_dir():
                n += sum(1 for f in d.glob("*.md") if f.name.lower() != "readme.md")
    return n


def new_sources(instances, ledger):
    """Every un-ledgered learning: documented failures (RCAs) + non-failure notes."""
    yield from new_rcas(instances, ledger)
    yield from new_learnings(instances, ledger)


def structural_cause(text):
    m = re.search(r"##\s*Structural root cause\s*\n(.+?)(?:\n##\s|\Z)", text, re.S | re.I)
    return (m.group(1).strip() if m else text[:1500]).strip()


def rca_title(text):
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return m.group(1).strip() if m else "untitled"


#: Unattended fleet work (com.kipi.lessons-daily runs lessons-daily.sh, which
#: runs this), so both calls bill a fleet API key through the one metered door
#: (ASK-4311). With no key the door exits 4: the distill returns None and the
#: verify fails closed, the same as any failed call, never a plan fallback.
DOOR_ACTOR = "lessons-distill"


def distill_with_claude(title, cause):
    """Return {title, body, kind} HOW-only, or None on failure."""
    prompt = (
        "Turn this engineering learning into a REUSABLE, HOW-ONLY lesson for engineers on "
        "unrelated projects. Output STRICT JSON {\"title\":..,\"body\":..,\"kind\":\"pattern|methodology\"}. "
        "RULES: the body is a net-new general restatement; NO client/product/person/company names, NO "
        "file paths, NO specifics that identify the source. Title is short and generic.\n\n"
        f"Learning: {title}\nDetail:\n{cause[:1800]}"
    )
    try:
        r = lean_call.run(["claude", "-p", prompt], capture_output=True, text=True, timeout=120,
                          runner=fleet_door.runner(DOOR_ACTOR),
                          job="lesson-distill")  # the routing table's row (ASK-4013)
        m = re.search(r"\{.*\}", r.stdout, re.S)
        obj = json.loads(m.group(0)) if m else None
    except Exception:
        return None
    if not obj or obj.get("kind") not in ("pattern", "methodology"):
        return None
    return {"title": str(obj["title"]).strip(), "body": str(obj["body"]).strip(), "kind": obj["kind"]}


def llm_verify_clean(text, mode):
    """Semantic backstop. mode: real (ask claude), clean (test: pass), held (test: fail)."""
    if mode == "clean":
        return True
    if mode == "held":
        return False
    prompt = ("Does the text contain ANY specific real client, product, person, company, matter, or "
              "identifying number/codename? Reply exactly CLEAN or HELD.\n\n" + text[:2000])
    try:
        r = lean_call.run(["claude", "-p", prompt], capture_output=True, text=True, timeout=90,
                          runner=fleet_door.runner(DOOR_ACTOR),
                          job="lesson-verify")  # the routing table's row (ASK-4013)
        return r.stdout.strip().upper().startswith("CLEAN")
    except Exception:
        return False  # fail-closed: cannot verify -> hold


def slugify(title):
    s = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return s[:60] or "lesson"


def gate(title, body, roster, verify_mode):
    """Return (published_text_or_None, held_reason_or_None). Fail-closed."""
    combined = f"{title}\n{body}"
    scrubbed, _hits = scrub_mod.scrub(combined, roster)
    if not scrub_mod.is_clean(scrubbed, roster):
        return None, "deterministic scrub could not clear all client-data signals"
    if not llm_verify_clean(scrubbed, verify_mode):
        return None, "LLM semantic check flagged a residual real entity"
    return scrubbed, None


def held_source_link(path):
    """Provenance for a held lesson, as a fleet-relative markdown link.

    Was a bare absolute path (`source: /Users/<name>/projects/cole-gtm/...`),
    which put a machine-specific home directory into a committed file and made
    validate-separation's Gate 1.3b read the held file as a dated instance fact
    (ASK-191). Relative-and-linked fixes both: the path stops naming a person's
    home, and a `Source:` line pointing at a document you can open is a
    citation, not an identity.

    Fleet root = the parent of the instance repo, so the link resolves for any
    checkout layout rather than only the author's.
    """
    source = Path(path).resolve()
    fleet_root = Path(__file__).resolve().parents[4]
    try:
        relative = source.relative_to(fleet_root)
    except ValueError:
        # Outside the fleet root: keep the name, drop the leading directories
        # rather than emitting somebody's home directory.
        relative = Path(source.name)
    return f"[{relative.name}](../{relative.as_posix()})"


class LessonRefused(Exception):
    """lessons-validator.py would refuse the lesson this run was about to publish."""


def _validator():
    # Load the hook's own module so the writer and the hook share ONE judge (K5, ASK-4339).
    # A second copy of the rules here would drift from the hook the first time one changes.
    import importlib.util
    spec = importlib.util.spec_from_file_location("lessons_validator", Path(__file__).with_name("lessons-validator.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# Fixed strings, never text from the source: prose_accepted fans to every instance in a
# frontmatter line, and a source note can name a client. The scrub gate cleans the body;
# nothing would scrub this field, so it carries no source text at all.
ACCEPT_REASON = {
    "rca": "auto-distilled from a documented failure, scrub gate cleared, no code holder yet",
    "learnings": "auto-distilled from a learning note, scrub gate cleared, no code holder yet",
}


def write_lesson(lessons_dir, distilled, published_text, stamp, used_ids, source_kind="rca"):
    title = published_text.split("\n", 1)[0].strip() or distilled["title"]
    body = published_text.split("\n", 1)[1].strip() if "\n" in published_text else ""
    base = slugify(title); lid = base; n = 2
    while lid in used_ids or (lessons_dir / f"{lid}.md").exists():
        lid = f"{base}-{n}"; n += 1
    used_ids.add(lid)
    reason = ACCEPT_REASON.get(source_kind, ACCEPT_REASON["rca"])
    doc = (f"---\nid: {lid}\nkind: {distilled['kind']}\ntitle: {title}\ndate: {stamp}\n"
           f"prose_accepted: {stamp} {reason}\n---\n\n{body}\n")
    errs = _validator().check_text(doc, f"{lid}.md", str(lessons_dir.resolve().parent.parent))
    if errs:
        raise LessonRefused("; ".join(errs))
    (lessons_dir / f"{lid}.md").write_text(doc)
    return lid, title


def flush_ledger(ledger_path, ledger):
    """Write the ledger durably, and atomically, after every processed source.

    Was written once after the loop. Each lesson file is written to disk inside the
    loop, so a run killed mid-loop left published lessons with NO row: they traced to
    nothing forever, and the next night re-distilled the same un-ledgered sources and
    shipped `-2` duplicates of them (ASK-539, codex PR #370 round 3). Flushing per
    source bounds the window to one source instead of a whole run.

    tmp + os.replace, not write_text: a truncating write killed halfway leaves a
    corrupt ledger, which is worse than the gap it was closing -- the next run reads
    nothing and re-distills EVERY source.
    """
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = ledger_path.with_suffix(ledger_path.suffix + ".tmp")
    tmp.write_text(json.dumps(ledger, indent=2))
    os.replace(tmp, ledger_path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--registry", default=str(kipi_registry.resolve(REPO_ROOT) or REPO_ROOT / "instance-registry.json"))
    ap.add_argument("--lessons-dir", default=str(REPO_ROOT / "q-system" / "lessons"))
    ap.add_argument("--held-dir", default=str(REPO_ROOT / "lesson-candidates"))
    ap.add_argument("--ledger", default=str(REPO_ROOT / "lesson-candidates" / ".processed.json"))
    ap.add_argument("--distilled-file", default=None, help="JSON {source_hash:{title,body,kind}} (test)")
    ap.add_argument("--test-verify", default="real", choices=["real", "clean", "held"])
    ap.add_argument("--limit", type=int, default=0, help="max learnings this run (0=all)")
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    if not Path(args.registry).exists():
        print(json.dumps({"skipped": "no registry (run from skeleton)"})); return 0

    lessons_dir = Path(args.lessons_dir); held_dir = Path(args.held_dir)
    ledger_path = Path(args.ledger)
    ledger = json.loads(ledger_path.read_text()) if ledger_path.exists() else {}
    injected = json.loads(Path(args.distilled_file).read_text()) if args.distilled_file else None
    roster = scrub_mod.codenames_from_registry(args.registry)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    used_ids = set()
    published, held, scanned = [], [], 0

    intake, skipped_dead = load_intake(args.registry)
    for name, path, h, text in new_sources(intake, ledger):
        if args.limit and scanned >= args.limit:
            break
        scanned += 1
        distilled = (injected.get(h) if injected is not None
                     else distill_with_claude(rca_title(text), structural_cause(text)))
        if not distilled:
            continue  # distillation failed/absent -> leave unprocessed, retry next run
        published_text, held_reason = gate(distilled["title"], distilled["body"], roster, args.test_verify)
        if args.dry:
            (published.append(distilled["title"]) if published_text else held.append(distilled["title"]))
            continue
        if published_text:
            lessons_dir.mkdir(parents=True, exist_ok=True)
            try:
                lid, title = write_lesson(lessons_dir, distilled, published_text, stamp, used_ids,
                                          Path(path).parent.name)
            except LessonRefused as e:
                # Held, not published, and the run goes on: one lesson the validator refuses
                # must not stop the other sources from being distilled tonight.
                published_text, held_reason = None, "lessons-validator refused: " + str(e)
        if published_text:
            published.append(title)
        else:
            held_dir.mkdir(parents=True, exist_ok=True)
            (held_dir / f"held-{h}.md").write_text(
                f"# HELD lesson (not published)\n\nreason: {held_reason}\n"
                f"source: {held_source_link(path)}\n\n"
                f"proposed title: {distilled['title']}\n\n{distilled['body']}\n")
            held.append(distilled["title"])
        row = {"instance": public_instance_label(name),
               "status": "published" if published_text else "held", "date": stamp}
        if published_text:
            # Provenance: which lesson this source became. Without it the ledger said a source
            # was published but no published lesson traced back to anything (ASK-539).
            row["lesson_id"] = lid
        ledger[h] = row
        # Durable NOW, not after the loop: the lesson file above is already on disk.
        flush_ledger(ledger_path, ledger)

    if not args.dry and not ledger_path.exists():
        # Nothing was processed (no new sources): still materialize the ledger so a
        # first run on a fresh checkout leaves the file the daily job commits.
        flush_ledger(ledger_path, ledger)

    print(json.dumps({"scanned": scanned, "published": published, "held": held,
                      "skipped_dead": skipped_dead,
                      "candidates": count_candidates(intake)}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
