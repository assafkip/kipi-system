#!/usr/bin/env python3
"""Print each ticket's PR sizes, review rounds and first read. Rounds come from the
reviewer's own ledger, one row per usable read: a carried approval, a failed run and a
refused read are not in it. Two readers of one head are one round. This script writes nothing."""
from __future__ import annotations
import argparse
import json
import re
import runpy
import statistics
import subprocess
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
APPROVE = {"APPROVE", "APPROVE WITH NITS"}
UNREAD_SIZE = "unread size or unknown first read"
OPEN_PR = "open PR"
CREATED_BEFORE = "created before the first stamp in the main ledger"


def read_rows(root, problems):
    rows = []
    for folder in (root, root / "codex"):
        ledger = folder / ".work-rounds.jsonl"
        if not ledger.is_file():
            problems.append(f"{ledger}: no ledger")
            continue
        for number, line in enumerate(ledger.read_text().splitlines(), 1):
            try:
                row = json.loads(line)
                if "struck" in row:
                    continue
                match = re.search(r"-(\d{8}-\d{6})\.md$", str(row.get("review")))
                if not match or any(not row.get(key) for key in ("slug", "pr", "head", "review")):
                    raise ValueError
                rows.append(dict(slug=str(row["slug"]), pr=int(row["pr"]), head=str(row["head"]),
                                 issue=str(row.get("issue") or "").strip(),
                                 file=folder / Path(str(row["review"])).name, stamp=match.group(1)))
            except (AttributeError, TypeError, ValueError):
                problems.append(f"{ledger}:{number}: unreadable ledger row")
    return rows


def verdicts_of(paths):
    script = ('. "$1"; shift; for f; do printf "%s\\t%s\\n" "$f" '
              '"$(resolve_verdict "$(extract_verdict "$f")" "$(verdict_from_findings "$f")")"; done')
    cmd = ["bash", "-c", script, "_", str(Path(__file__).with_name("pr-verdict-lib.sh"))]
    out = subprocess.run(cmd + list(map(str, paths)), capture_output=True, text=True)
    return dict(line.split("\t", 1) for line in out.stdout.splitlines() if "\t" in line)


def first_reads(prs, problems):
    selected = {}
    for key, reads in prs.items():
        head = min(reads, key=lambda row: row["stamp"])["head"]
        selected[key] = [row for row in reads if row["head"] == head]
    paths = sorted({str(row["file"]) for reads in selected.values() for row in reads})
    found = verdicts_of(paths)
    problems.extend(f"review {path}: missing file or empty verdict" for path in paths if not found.get(path))
    values = {key: [found.get(str(row["file"])) for row in reads] for key, reads in selected.items()}
    # A first read needs every reader of that head to approve.
    return {key: "unknown" if not all(items) else
            "yes" if all(item in APPROVE for item in items) else "no"
            for key, items in values.items()}


def ask_github(slug, numbers):
    owner, _, name = slug.partition("/")
    fields = " ".join(f"p{n}:pullRequest(number:{n}){{number state createdAt additions deletions "
                      f"files(first:100){{nodes{{path additions deletions changeType}}}}}}" for n in numbers)
    query = (f'query($owner:String!,$name:String!){{repository(owner:$owner,name:$name)'
             f'{{registry:object(expression:"HEAD:instance-registry.json"){{id}} {fields}}}}}')
    cmd = ["gh", "api", "graphql", "-f", "query=" + query,
           "-f", "owner=" + owner, "-f", "name=" + name]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        return {}, str(exc)
    reason = " ".join(out.stderr.split())[:200] or "gh returned no repository"
    try:
        repository = json.loads(out.stdout)["data"]["repository"]
    except (ValueError, KeyError, TypeError):
        repository = None
    return (repository, "") if repository is not None else ({}, reason)


def pr_sizes(prs, rule, problems):
    sizes = {}
    for slug in sorted({key[0] for key in prs}):
        numbers = sorted(number for row_slug, number in prs if row_slug == slug)
        for start in range(0, len(numbers), 20):
            batch = numbers[start:start + 20]
            repo, reason = ask_github(slug, batch)
            skeleton = repo.get("registry") is not None
            for number in batch:
                node = repo.get(f"p{number}")
                if not isinstance(node, dict):
                    problems.append(f"size {slug}#{number}: {reason or 'pull request not found'}")
                    continue
                # The file filter only subtracts, so files past the first 100 still count.
                files = (node.get("files") or {}).get("nodes") or []
                lines = int(node["additions"]) + int(node["deletions"])
                lines -= sum(c["additions"] + c["deletions"] for c in files
                             if c["changeType"] == "DELETED" or rule.pr_uncounted(c["path"], skeleton))
                created = datetime.fromisoformat(node["createdAt"].replace("Z", "+00:00")).timestamp()
                sizes[slug, number] = dict(lines=lines, state=str(node.get("state") or ""), created=created)
    return sizes


def left_out_reason(keys, info, start):
    if any(info[key].get("lines") is None or info[key]["first"] == "unknown" for key in keys):
        return UNREAD_SIZE
    if any(info[key].get("state") == "OPEN" for key in keys):
        return OPEN_PR
    if any(info[key].get("created", start) < start for key in keys):
        return CREATED_BEFORE
    return ""


def print_comparison(rows, prs, tickets, info, rule, problems):
    start = datetime.strptime(min(row["stamp"] for row in rows), "%Y%m%d-%H%M%S").timestamp()
    classified = [(keys, left_out_reason(keys, info, start)) for keys in tickets.values()]
    reasons = Counter(reason for keys, reason in classified if reason)
    kept = [keys for keys, reason in classified if not reason]
    for label in (UNREAD_SIZE, OPEN_PR, CREATED_BEFORE):
        print(f"left out: {reasons[label]} ticket(s) {label}")
    for label, keyed in (("tickets", kept), ("PRs", [[key] for keys in kept for key in keys])):
        small = [keys for keys in keyed if all(info[key]["lines"] <= rule.PR_MAX_LINES for key in keys)]
        big = [keys for keys in keyed if keys not in small]
        summaries = []
        for grouped in (small, big):
            yes = sum(all(info[key]["first"] == "yes" for key in keys) for keys in grouped)
            rounds = [sum(info[key]["rounds"] for key in keys) for keys in grouped]
            summaries.append("none" if not grouped else (
                f"{len(grouped)}, first read yes {round(100 * yes / len(grouped), 1):g}% "
                f"({yes}/{len(grouped)}), median rounds {statistics.median(rounds):g}"))
        print(f"{label}: small " + " | big ".join(summaries))
    period = f"{min(row['stamp'] for row in rows)} to {max(row['stamp'] for row in rows)}"
    print("\n".join([f"period: {period} (review stamps are local time)",
                     f"totals: {len(rows)} reads, {len(prs)} PRs, {len(tickets)} tickets",
                     f"unreadable records: {len(problems)}",
                     *(f"  {problem}" for problem in problems),
                     "limits: size is the PR's final size with its repairs. A ticket with only small PRs "
                     "is also a smaller ticket, newer, and other work. This is a link, not a cause."]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviews-dir", default="~/.config/kipi/pr-reviews")
    problems = []
    rows = read_rows(Path(parser.parse_args(argv).reviews_dir).expanduser(), problems)
    if not rows:
        print(f"ticket-cost: no reads. {'; '.join(problems)}", file=sys.stderr)
        return 1
    prs = {}
    for row in rows:
        prs.setdefault((row["slug"], row["pr"]), []).append(row)
    issues = {key: next((row["issue"] for row in reads if row["issue"]), "") for key, reads in prs.items()}
    first = first_reads(prs, problems)
    sys.dont_write_bytecode = True
    rule = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("change-size.py"))))
    sizes = pr_sizes(prs, rule, problems)
    for key, reads in prs.items():
        sizes.setdefault(key, {}).update(rounds=len({row["head"] for row in reads}), first=first[key])
    tickets = {ident: [key for key in issues if issues[key] == ident]
               for ident in set(issues.values()) - {""}}
    for ident, keys in sorted(
            tickets.items(), key=lambda pair: int("".join(re.findall(r"\d+$", pair[0])) or 0)):
        states = [sizes[key]["first"] for key in keys]
        state = "no" if "no" in states else ("yes" if all(s == "yes" for s in states) else "unknown")
        # Parts of a ticket are summed: a ticket cut in five has five easy reads.
        cells = [f"{ident} rounds={sum(sizes[key]['rounds'] for key in keys)} first read={state}"]
        for key in sorted(keys):
            cells.append(f"{key[0]}#{key[1]} lines={sizes[key].get('lines', 'unknown')} "
                         f"rounds={sizes[key]['rounds']} first read={sizes[key]['first']}"
                         + (f" state={sizes[key]['state']}" if sizes[key].get("state") == "OPEN" else ""))
        print(" | ".join(cells))
    for key in sorted(key for key in issues if not issues[key]):
        print(f"no ticket: {key[0]}#{key[1]}")
    print_comparison(rows, prs, tickets, sizes, rule, problems)
    return 0

if __name__ == "__main__":
    sys.exit(main())