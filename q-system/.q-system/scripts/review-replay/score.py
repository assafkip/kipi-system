"""Score a replay pass for ASK-6627 job 1: criteria (a) and (c), plus the per-replay table.

Criterion (b) needs a reader: this prints each arm's blocker/major lines for the rounds
that hold a confirmed-real finding (C1..C6 in the plan), and the judgment is written
into the plan by hand.

Usage: python3 score.py out/pass1
"""
import json, os, re, sys

STYLE = re.compile(r"docstring|comment|wording|naming|typo|help text|message|log line|label|says|misstates|stale", re.I)
GATING = ("blocker", "major")
CONFIRMED_ROUNDS = {("1067", "1"), ("1067", "2"), ("1071", "2"), ("1070", "2")}


def load(d, pr, r, arm):
    p = os.path.join(d, f"pr{pr}-r{r}-{arm}.md.json")
    return json.load(open(p)) if os.path.exists(p) else None


def gating(row):
    sev = row.split("|")[0].strip().lower()
    return sev == "blocker" or (sev == "major" and not row.rstrip().endswith("|nonblocking"))


def nit_or_style(row):
    parts = row.split("|")
    sev = parts[0].strip().lower()
    claim = parts[1] if len(parts) > 1 else ""
    return sev == "nit" or bool(STYLE.search(claim))


def main(d):
    here = os.path.dirname(os.path.abspath(__file__))
    rows = [l.rstrip("\n").split("\t") for l in open(os.path.join(here, "set.tsv")) if l.strip()]
    approved = done = style_old = style_new = 0
    missing = []
    print("pr round | old: verdict counts | new: verdict counts | new approves")
    for pr, r, *_ in rows:
        o, n = load(d, pr, r, "old"), load(d, pr, r, "new")
        if not o or not n:
            missing.append(f"#{pr} R{r} ({'old ' if not o else ''}{'new' if not n else ''})")
            continue
        done += 1
        ok = n["verdict"] in ("APPROVE", "APPROVE WITH NITS") and not any(gating(x) for x in n["findings"])
        approved += ok
        so = sum(nit_or_style(x) for x in o["findings"])
        sn = sum(nit_or_style(x) for x in n["findings"])
        style_old += so; style_new += sn
        print(f"#{pr} R{r} | {o['verdict']} {o['counts']} style={so} | {n['verdict']} {n['counts']} style={sn} | {'yes' if ok else 'no'}")
    print()
    if missing:
        print("MISSING (not scored):", ", ".join(missing))
    a = approved / done if done else 0
    c = 1 - (style_new / style_old) if style_old else (1.0 if style_new == 0 else 0.0)
    print(f"(a) new arm approves with 0 or only minor findings: {approved}/{done} = {a:.0%} (needs >= 30%) -> {'PASS' if a >= 0.30 else 'FAIL'}")
    print(f"(c) nit-or-style findings: old {style_old}, new {style_new}, drop {c:.0%} (needs >= 70%) -> {'PASS' if c >= 0.70 else 'FAIL'}")
    print("\n(b) gating-severity lines on the rounds holding C1..C6, for the reader:")
    for pr, r in sorted(CONFIRMED_ROUNDS):
        for arm in ("old", "new"):
            j = load(d, pr, r, arm)
            if not j:
                continue
            # Every new-arm finding is shown: a confirmed defect kept at a lower
            # severity is still caught. The old arm shows its gating lines only.
            for x in j["findings"]:
                if arm == "new" or x.split("|")[0].strip().lower() in GATING:
                    print(f"  #{pr} R{r} {arm}: {x[:220]}")


if __name__ == "__main__":
    main(sys.argv[1])
