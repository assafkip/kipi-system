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
SHARED_PR = "PR recorded under two tickets"
PART_RE = r"\bpart (?:\d+|one|two|three|four|five|\([a-h]\))(?!\w)"
SAME_SIZE = 4
TOO_FEW = 20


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
    fields = " ".join(
        f"p{n}:pullRequest(number:{n}){{number state createdAt additions deletions title body "
        "baseRefName headRefName mergedAt files(first:100){totalCount nodes{path additions "
        "deletions changeType}} timelineItems(first:20,itemTypes:[BASE_REF_CHANGED_EVENT,"
        "AUTOMATIC_BASE_CHANGE_SUCCEEDED_EVENT]){nodes{... on BaseRefChangedEvent{previousRefName} "
        "... on AutomaticBaseChangeSucceededEvent{oldBase}}}}" for n in numbers)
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


def read_files(slug, number, node):
    # GitHub's graphql answer stops at 100 files, and a file that is not read cannot be taken off the size.
    file_nodes = (node.get("files") or {}).get("nodes") or []
    total = int((node.get("files") or {}).get("totalCount") or len(file_nodes))
    if total <= len(file_nodes):
        return [(c["path"], int(c["additions"]) + int(c["deletions"]),
                 c["changeType"] == "DELETED") for c in file_nodes], len(file_nodes)
    cmd = ["gh", "api", "--paginate", f"repos/{slug}/pulls/{number}/files",
           "--jq", ".[] | [.filename, .status, .changes] | @json"]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=True)
        rest = [json.loads(line) for line in out.stdout.splitlines() if line.strip()]
    except (OSError, subprocess.SubprocessError, ValueError):
        return None, len(file_nodes)
    if total > 3000 or len(rest) < total:
        return None, len(rest)
    return [(str(row[0]), int(row[2]), row[1] == "removed") for row in rest], len(rest)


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
                files, count = read_files(slug, number, node)
                if files is None:
                    total = int((node.get("files") or {}).get("totalCount") or 0)
                    problems.append(f"size {slug}#{number}: only {count} of {total} files read")
                lines = None if files is None else int(node["additions"]) + int(node["deletions"]) - sum(
                    changes for path, changes, deleted in files
                    if deleted or rule.pr_uncounted(path, skeleton))
                created = datetime.fromisoformat(node["createdAt"].replace("Z", "+00:00")).timestamp()
                timeline = (node.get("timelineItems") or {}).get("nodes") or []
                bases = [node.get("baseRefName")] + [
                    item.get("previousRefName") or item.get("oldBase") for item in timeline]
                info = dict(state=str(node.get("state") or ""), created=created,
                            merged=bool(node.get("mergedAt")), head=str(node.get("headRefName") or ""),
                            bases=[str(base) for base in bases if base],
                            says_part=re.search(PART_RE, f"{node.get('title') or ''} "
                                                f"{node.get('body') or ''}", re.I) is not None)
                if lines is not None:
                    info["lines"] = lines
                sizes[slug, number] = info
    return sizes


def planned_parts(keys, info):
    planned = {key for key in keys if info[key].get("says_part")}
    for key in keys:
        for other in keys:
            if (key != other and key[0] == other[0] and info[key]["head"] != info[other]["head"]
                    and info[other]["head"] in info[key]["bases"]):
                planned.update((key, other))
    return planned


def left_out_reason(keys, info, start):
    if any(info[key].get("lines") is None or info[key]["first"] == "unknown" for key in keys):
        return UNREAD_SIZE
    if any(info[key].get("shared") for key in keys):
        return SHARED_PR
    if any(info[key].get("state") == "OPEN" for key in keys):
        return OPEN_PR
    if any(info[key].get("created", start) < start for key in keys):
        return CREATED_BEFORE
    return ""


def side_summary(grouped, info):
    if not grouped:
        return "none"
    yes = sum(all(info[key]["first"] == "yes" for key in keys) for keys in grouped)
    rounds = [sum(info[key]["rounds"] for key in keys) for keys in grouped]
    return (f"{len(grouped)}, first read yes {round(100 * yes / len(grouped), 1):g}% "
            f"({yes}/{len(grouped)}), median rounds {statistics.median(rounds):g}")


def print_same_size(kept, info, rule):
    low, high = rule.PR_MAX_LINES + 1, SAME_SIZE * rule.PR_MAX_LINES
    groups = {"cut": [], "one": [], "several": []}
    cut_any = nothing = 0
    for keys in kept:
        merged = [key for key in keys if info[key].get("merged")]
        if not merged:
            nothing += 1
            continue
        cut = sum(key in planned_parts(keys, info) for key in merged) >= 2
        cut_any += cut
        total = sum(info[key]["lines"] for key in merged)
        if not rule.PR_MAX_LINES < total <= high:
            continue
        group = "one" if len(merged) == 1 else "cut" if cut else "several"
        groups[group].append(keys)
    print(f"same size, {low} to {high} merged lines per ticket:")
    for label, name in (("cut in planned parts", "cut"), ("one change", "one"),
                        ("several changes, no plan written (later repairs or other work)", "several")):
        grouped = groups[name]
        text = side_summary(grouped, info)
        if grouped:
            totals = [sum(info[key]["lines"] for key in keys if info[key].get("merged"))
                      for keys in grouped]
            text += f", median lines {statistics.median(totals):g}"
        if len(grouped) < TOO_FEW:
            text += ", too few to decide"
        print(f"  {label}: {text}")
    print(f"  cut tickets of any size: {cut_any}; tickets with nothing merged: {nothing}")


def print_comparison(rows, prs, tickets, info, rule, problems):
    start = datetime.strptime(min(row["stamp"] for row in rows), "%Y%m%d-%H%M%S").timestamp()
    classified = [(keys, left_out_reason(keys, info, start)) for keys in tickets.values()]
    reasons = Counter(reason for keys, reason in classified if reason)
    kept = [keys for keys, reason in classified if not reason]
    for label in (UNREAD_SIZE, OPEN_PR, CREATED_BEFORE, SHARED_PR):
        print(f"left out: {reasons[label]} ticket(s) {label}")
    for label, keyed in (("tickets", kept), ("PRs", [[key] for keys in kept for key in keys])):
        small = [keys for keys in keyed if all(info[key]["lines"] <= rule.PR_MAX_LINES for key in keys)]
        big = [keys for keys in keyed if keys not in small]
        summaries = [side_summary(grouped, info) for grouped in (small, big)]
        print(f"{label}: small " + " | big ".join(summaries))
    period = f"{min(row['stamp'] for row in rows)} to {max(row['stamp'] for row in rows)}"
    print("\n".join([f"period: {period} (review stamps are local time)",
                     f"totals: {len(rows)} reads, {len(prs)} PRs, {len(tickets)} tickets",
                     f"unreadable records: {len(problems)}",
                     *(f"  {problem}" for problem in problems)]))
    print_same_size(kept, info, rule)
    print("limits: size is the PR's final size with its repairs. A ticket with only small PRs "
          "is also a smaller ticket, newer, and other work. This is a link, not a cause. "
          "Planned parts are known only from a stacked branch or the words 'part N' in the pull "
          "request.")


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
    recorded = {key: sorted({row["issue"] for row in reads if row["issue"]}) for key, reads in prs.items()}
    first = first_reads(prs, problems)
    sys.dont_write_bytecode = True
    rule = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("change-size.py"))))
    sizes = pr_sizes(prs, rule, problems)
    for key, reads in prs.items():
        sizes.setdefault(key, {}).update(rounds=len({row["head"] for row in reads}), first=first[key])
    for key in [key for key, names in recorded.items() if len(names) > 1]:
        problems.append(f"PR {key[0]}#{key[1]}: recorded under {' and '.join(recorded[key])}")
        sizes[key]["shared"] = True
    tickets = {ident: [key for key, names in recorded.items() if ident in names]
               for ident in {name for names in recorded.values() for name in names}}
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
    for key in sorted(key for key, names in recorded.items() if not names):
        print(f"no ticket: {key[0]}#{key[1]}")
    print_comparison(rows, prs, tickets, sizes, rule, problems)
    return 0


if __name__ == "__main__":
    sys.exit(main())