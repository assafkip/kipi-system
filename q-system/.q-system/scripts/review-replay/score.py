"""Score a replay pass for ASK-6627 job 1: criteria (a) and (c), plus the per-replay table.

Criterion (b) needs a reader: this prints each arm's blocker/major lines for the rounds
that hold a confirmed-real finding (C1..C6 in the plan), and the judgment is written
into the plan by hand.

Usage:
  python3 score.py out/pass3                    score; refuses with unlabelled findings
  python3 score.py out/pass3 --template > t.tsv one row per finding, label column empty
  options: --labels FILE (default <pass>/labels.tsv)  --set FILE (default <pass>/../../set.tsv)
           --samples N (default 3 for -s<K> files, 1 for pass 1-3 files; a round short of N is MISSING)
  exit 2 = unlabelled findings, exit 3 = no round has its full samples

Labels file: TSV `key<TAB>label<TAB>finding`, label is `style` or `substance`, written
by a second reader. The key carries a hash of the finding text, so an edited or
re-run output reads as unlabelled instead of inheriting a stale label.

Why labels and not a regex: pass 3's word regex counted at least 5 real majors as
style, including confirmed major C4 ("Delta-added messages interpolate unset ...").
Why 3 samples: one sample per round was as noisy as the prompt edit. RCA:
q-system/output/rca/rca-ask6627-prs-never-converge-2026-12-09.md, addendum 2026-12-10.
"""
import glob, hashlib, json, os, sys
from collections import Counter

GATING = ("blocker", "major")
LABELS = ("style", "substance")
RUN_SAMPLES = 3  # run.sh SAMPLES default; pass --samples N for a pass run with another
CONFIRMED_ROUNDS = {("1067", "1"), ("1067", "2"), ("1071", "2"), ("1070", "2")}


def sample_paths(d, pr, r, arm):
    # run.sh writes -s<K> per sample; pass 1-3 predate it and hold one unnumbered file.
    paths = sorted(glob.glob(os.path.join(d, f"pr{pr}-r{r}-{arm}-s*.md.json")))
    legacy = os.path.join(d, f"pr{pr}-r{r}-{arm}.md.json")
    return paths or ([legacy] if os.path.exists(legacy) else [])


def finding_key(path, idx, text):
    digest = hashlib.sha1(text.encode()).hexdigest()[:10]
    return f"{os.path.basename(path)}#{idx}#{digest}"


def load_samples(d, pr, r, arm):
    out = []
    for p in sample_paths(d, pr, r, arm):
        try:
            j = json.load(open(p))
        except ValueError:
            # A run killed mid-write leaves a truncated record: a missing sample, not a crash.
            continue
        j["keys"] = [finding_key(p, i, x) for i, x in enumerate(j["findings"])]
        out.append(j)
    return out


def read_labels(path):
    labels = {}
    if not os.path.exists(path):
        return labels
    for line in open(path):
        if line.strip() and not line.startswith("#"):
            parts = line.rstrip("\n").split("\t")
            labels[parts[0]] = parts[1].strip().lower() if len(parts) > 1 else ""
    return labels


def gating(row):
    sev = row.split("|")[0].strip().lower()
    return sev == "blocker" or (sev == "major" and not row.rstrip().endswith("|nonblocking"))


def approves(j):
    return j["verdict"] in ("APPROVE", "APPROVE WITH NITS") and not any(gating(x) for x in j["findings"])


def style_count(j, labels):
    return sum(labels[k] == "style" for k in j["keys"])


def majority_true(flags):
    # Strict majority of the samples present: 2 of 3, 1 of 1. A 1-1 split is not a pass.
    return sum(flags) * 2 > len(flags)


def median_low(values):
    # The count at least half the samples reach; the low median on an even split.
    s = sorted(values)
    return s[(len(s) - 1) // 2]


def majority_verdict(samples):
    top = Counter(j["verdict"] for j in samples).most_common()
    return top[0][0] if len(top) == 1 or top[0][1] > top[1][1] else "SPLIT"


def collect(d, rows, expected):
    rounds, missing = [], []
    for pr, r, *_ in rows:
        o, n = load_samples(d, pr, r, "old"), load_samples(d, pr, r, "new")
        if len(o) < expected or len(n) < expected:
            # A round with crashed samples is not scored: 1 surviving approval of 3 would
            # read as a 1-of-1 majority and flip (a) (PR #1080 review round 1, major).
            missing.append(f"#{pr} R{r} (old {len(o)}/{expected}, new {len(n)}/{expected})")
            continue
        rounds.append((pr, r, o, n))
    return rounds, missing


def expected_samples(d):
    # Fixed by the file format, never inferred from what survived: a pass killed after
    # its first sample loop holds s1 everywhere, and a max-of-observed count read that
    # as a complete 1-sample pass (PR #1080 review round 2, major). run.sh's default is 3.
    return RUN_SAMPLES if glob.glob(os.path.join(d, "pr*-s*.md.json")) else 1


def unlabelled(rounds, labels):
    bad = []
    for _, _, o, n in rounds:
        for j in o + n:
            bad += [(k, x) for k, x in zip(j["keys"], j["findings"]) if labels.get(k) not in LABELS]
    return bad


def arm_cell(samples, labels):
    style = median_low([style_count(j, labels) for j in samples])
    counts = samples[0]["counts"] if len(samples) == 1 else [j["counts"] for j in samples]
    size = "" if len(samples) == 1 else f" n={len(samples)}"
    return f"{majority_verdict(samples)} {counts} style={style}{size}", style


def print_rounds(rounds, labels):
    approved = style_old = style_new = 0
    print("pr round | old: verdict counts | new: verdict counts | new approves")
    for pr, r, o, n in rounds:
        ok = majority_true([approves(j) for j in n])
        old_cell, so = arm_cell(o, labels)
        new_cell, sn = arm_cell(n, labels)
        approved += ok; style_old += so; style_new += sn
        print(f"#{pr} R{r} | {old_cell} | {new_cell} | {'yes' if ok else 'no'}")
    return approved, style_old, style_new


def print_confirmed(d):
    print("\n(b) rounds holding C1..C6 (ASK-6627 set), for the reader: old arm gating lines, new arm every line:")
    for pr, r in sorted(CONFIRMED_ROUNDS):
        for arm in ("old", "new"):
            for s, j in enumerate(load_samples(d, pr, r, arm), 1):
                # Every new-arm finding is shown: a confirmed defect kept at a lower
                # severity is still caught. The old arm shows its gating lines only.
                for x in j["findings"]:
                    if arm == "new" or x.split("|")[0].strip().lower() in GATING:
                        print(f"  #{pr} R{r} {arm} s{s}: {x[:220]}")


def print_template(rounds):
    print("# key\tlabel (style|substance)\tfinding")
    for _, _, o, n in rounds:
        for j in o + n:
            for k, x in zip(j["keys"], j["findings"]):
                print(f"{k}\t\t{x}")


def score(d, rounds, missing, labels):
    approved, style_old, style_new = print_rounds(rounds, labels)
    done = len(rounds)
    print()
    if missing:
        print("MISSING (not scored):", ", ".join(missing))
    a = approved / done if done else 0
    c = 1 - (style_new / style_old) if style_old else (1.0 if style_new == 0 else 0.0)
    print(f"(a) new arm approves with 0 or only minor findings: {approved}/{done} = {a:.0%} (needs >= 30%) -> {'PASS' if a >= 0.30 else 'FAIL'}")
    print(f"(c) labelled style findings (majority of samples): old {style_old}, new {style_new}, drop {c:.0%} (needs >= 70%) -> {'PASS' if c >= 0.70 else 'FAIL'}")
    print_confirmed(d)


def arg(argv, flag, default):
    return argv[argv.index(flag) + 1] if flag in argv else default


def main(argv):
    d = argv[0]
    set_path = arg(argv, "--set", os.path.join(d, "..", "..", "set.tsv"))
    rows = [l.rstrip("\n").split("\t") for l in open(set_path) if l.strip()]
    expected = int(arg(argv, "--samples", expected_samples(d)))
    rounds, missing = collect(d, rows, expected)
    if "--template" in argv:
        print_template(rounds)
        return 0
    labels_path = arg(argv, "--labels", os.path.join(d, "labels.tsv"))
    labels = read_labels(labels_path)
    bad = unlabelled(rounds, labels)
    if bad:
        # A finding with no label would silently count as substance and inflate the drop.
        print(f"REFUSED: {len(bad)} finding(s) have no style|substance label in {labels_path}", file=sys.stderr)
        for k, x in bad[:20]:
            print(f"  {k}\t{x[:120]}", file=sys.stderr)
        return 2
    if not rounds:
        # Zero scored rounds printed "drop 100% -> PASS" for (c) (PR #1080 review round 2).
        print(f"REFUSED: no round has {expected} samples per arm; MISSING: {', '.join(missing)}", file=sys.stderr)
        return 3
    score(d, rounds, missing, labels)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
