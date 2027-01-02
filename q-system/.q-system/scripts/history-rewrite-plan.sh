#!/usr/bin/env bash
# history-rewrite-plan.sh (ASK-6264): prepare, never push, a history rewrite that
# removes private tokens (client names) from a public repo.
#
#   history-rewrite-plan.sh --clone URL --tokens FILE [--rewrite]
#   history-rewrite-plan.sh --mirror DIR --tokens FILE [--rewrite | --verify]
#
#   (no mode)  scan: per token INDEX, the commits, messages and ref names that carry it
#   --rewrite  scan, rewrite with filter-repo, verify, write the founder's push script
#   --verify   exit 1 while any token is still in any blob, message or ref name
#
# Why tokens come from a FILE and print only as an index: the scar is ASK-6264. The test
# that guarded a fixture against a client name listed the name itself, so the guard
# published it on main. Nothing here may echo a token, and argv lands in shell history
# and hook logs, so a token is never an argument.
#
# Why only a bare mirror under $KIPI_HISTORY_REWRITE_ROOT: filter-repo rewrites every ref
# in place. destructive-op-deny.sh blocks it at the prompt; this script is the sanctioned
# path, so the refusal it would have given moves here. A live checkout is refused.
#
# Why the push is a written file and not a step: a force push of a public repo is the
# founder's irreversible act. Each ref carries --force-with-lease=<ref>:<old sha>, so a ref
# that moved after the mirror was cloned is refused, not overwritten.
#
# Exit: 0 ok, 1 verification failed (token still present, ref count or tree mismatch), 2 refused.
set -euo pipefail

ROOT="${KIPI_HISTORY_REWRITE_ROOT:-$HOME/.local/state/kipi/history-rewrite}"
REPLACEMENT='[redacted]'
MIRROR="" TOKENS="" CLONE="" MODE=scan

die() { echo "history-rewrite-plan: REFUSED: $*" >&2; exit 2; }
while [ $# -gt 0 ]; do
  case "$1" in
    --mirror) MIRROR="${2:-}"; shift 2 ;;
    --tokens) TOKENS="${2:-}"; shift 2 ;;
    --clone) CLONE="${2:-}"; shift 2 ;;
    --rewrite) MODE=rewrite; shift ;;
    --verify) MODE=verify; shift ;;
    -h|--help) sed -n 2,11p "$0"; exit 0 ;;
    *) die "unknown argument $1" ;;
  esac
done

[ -n "$TOKENS" ] && [ -r "$TOKENS" ] || die "--tokens FILE is required and must be readable"
mkdir -p "$ROOT"
ROOT_REAL="$(cd "$ROOT" && pwd -P)"

if [ -n "$CLONE" ]; then
  [ -z "$MIRROR" ] || die "give --clone or --mirror, not both"
  MIRROR="$ROOT_REAL/$(basename "$CLONE" .git)-$(date -u +%Y%m%dT%H%M%SZ).git"
  git clone --quiet --mirror "$CLONE" "$MIRROR"
fi
[ -n "$MIRROR" ] && [ -d "$MIRROR" ] || die "--mirror DIR (or --clone URL) is required"
MIRROR="$(cd "$MIRROR" && pwd -P)"
case "$MIRROR/" in "$ROOT_REAL"/*) ;; *) die "mirror is not under $ROOT_REAL" ;; esac
[ "$(git -C "$MIRROR" rev-parse --is-bare-repository)" = true ] || die "mirror is not a bare repo"

# Token list: client-name-guard.py load_tokens' parse (comments, blanks and tokens of 3
# chars or less dropped; the private-terms.json `exclude` spellings dropped, since those
# are recorded as public). Matching below is case-insensitive, as the guard's is. Scar
# (PR #1115 review): a case-sensitive first version left the lowercase spelling of a
# ruled name in 54 history lines and still printed VERIFIED.
TERMS="${KIPI_PRIVATE_TERMS:-$HOME/.config/kipi/private-terms.json}"
TOK_LIST="$(mktemp)"; WORK="$(mktemp -d)"; chmod 600 "$TOK_LIST"
trap 'rm -f "$TOK_LIST"; rm -r -f "$WORK"' EXIT
python3 - "$TOKENS" "$TERMS" > "$TOK_LIST" <<'PY'
import json, sys
try:
    items = json.load(open(sys.argv[2], encoding="utf-8")).get("exclude") or []
except (OSError, ValueError, AttributeError):
    items = []
excluded = {" ".join(x.lower().split()) for x in items if isinstance(x, str)}
for line in open(sys.argv[1], encoding="utf-8").read().splitlines():
    t = line.split("#", 1)[0].strip()
    if len(t) > 3 and " ".join(t.lower().split()) not in excluded:
        print(t)
PY
[ -s "$TOK_LIST" ] || die "no token longer than 3 characters (after exclusions) in the token file"

g() { git -C "$MIRROR" "$@"; }
ref_counts() { g for-each-ref --format='%(refname)' | awk -F/ '{print $2}' | sort | uniq -c | tr -s ' '; }

# Count per token. Word-bounded and case-insensitive, matching the rewrite's regex.
# -S and --grep match substrings; a commit only counts when its diff or message holds the
# token word-bounded, exactly as the rewrite regex sees it. Scar (this script's own test):
# a signed base holding a longer word that contains the token was counted, so the rewrite
# moved it and every ref above it.
word_filter() {  # stdin: shas; $1: token; $2: git show format (%B message, or patch)
  TOK="$1" FMT="$2" MIRROR="$MIRROR" python3 -c '
import os, re, subprocess, sys
pat = re.compile(rb"(?<![A-Za-z0-9])" + re.escape(os.environ["TOK"].encode()) + rb"(?![A-Za-z0-9])", re.I)
for c in sys.stdin.read().split():
    args = ["git", "-C", os.environ["MIRROR"], "show", "--no-ext-diff", "--format=%B"]
    args += ["--no-patch"] if os.environ["FMT"] == "msg" else ["--format=", "-p", "-m", "--text"]
    if pat.search(subprocess.run(args + [c], capture_output=True, check=True).stdout):
        print(c)'
}

# The verdict: every reachable object (blob, tree, commit, tag), raw bytes, under the rewrite's
# own regex. Scar (Codex on PR #1115): the first verifier grepped `log -p` with grep -w, so a
# token added only inside a merge (no merge diff by default), only in a binary blob ("Binary
# files differ") or only between underscores (grep -w calls _ a word char) read as 0, and the
# rewrite said "nothing to rewrite" while the token stayed readable at the tip. filter-repo
# skips blobs holding a NUL byte, so a binary-only token is caught here and the run refuses.
object_hits() {  # stdout: one count per token, in TOK_LIST order
  g rev-list --all --objects | cut -d' ' -f1 | g cat-file --batch | python3 -c '
import re, sys
toks = open(sys.argv[1], encoding="utf-8").read().splitlines()
pats = [re.compile(rb"(?<![A-Za-z0-9])" + re.escape(t.encode()) + rb"(?![A-Za-z0-9])", re.I) for t in toks]
n = [0] * len(pats)
inp = sys.stdin.buffer
while True:
    head = inp.readline()
    if not head:
        break
    body = inp.read(int(head.split()[2])); inp.read(1)
    for i, r in enumerate(pats):
        if r.search(body):
            n[i] += 1
print("\n".join(map(str, n)))' "$TOK_LIST"
}

scan() {
  local out="$1" i=0 tok blobs msgs refs objs total=0
  : > "$out"
  object_hits > "$WORK/objs"
  while IFS= read -r tok; do
    i=$((i + 1))
    # -m: a merge's own changes are invisible to -S without it.
    blobs=$(g log --all -m --format=%H -i -S"$tok" | sort -u | word_filter "$tok" patch | tee "$WORK/c$i" | wc -l | tr -d ' ')
    msgs=$(g log --all --format=%H -i -F --grep="$tok" | sort -u | word_filter "$tok" msg | tee "$WORK/m$i" | wc -l | tr -d ' ')
    refs=$(g for-each-ref --format='%(refname)' | grep -c -i -F -e "$tok" || true)
    objs=$(sed -n "${i}p" "$WORK/objs")
    echo "token#$i commits_with_blob=$blobs commits_with_message=$msgs ref_names=$refs objects=$objs" | tee -a "$out"
    total=$((total + refs + objs))
  done < "$TOK_LIST"
  echo "$total"
}

if [ "$MODE" = verify ]; then
  left=$(scan "$WORK/verify.txt" | tail -1)
  [ "$left" = 0 ] && { echo "VERIFY OK: 0 reachable objects and 0 ref names hold a token"; exit 0; }
  echo "VERIFY FAILED: $left token hits remain" >&2; exit 1
fi

echo "== scan before ($MIRROR)"
before_total=$(scan "$MIRROR.scan-before.txt" | tail -1)
cat "$MIRROR.scan-before.txt"
cat "$WORK"/c* "$WORK"/m* 2>/dev/null | sort -u > "$MIRROR.old-commits.txt"
echo "commits carrying a token: $(wc -l < "$MIRROR.old-commits.txt" | tr -d ' ')"
: > "$MIRROR.refs-carrying.txt"
while read -r c; do g for-each-ref --contains "$c" --format='%(refname)'; done \
  < "$MIRROR.old-commits.txt" | sort -u > "$MIRROR.refs-carrying.txt"
echo "refs carrying them: $(wc -l < "$MIRROR.refs-carrying.txt" | tr -d ' ') ($(awk -F/ '{print $2}' "$MIRROR.refs-carrying.txt" | sort | uniq -c | tr -s ' ' | paste -sd, -))"
[ "$MODE" = rewrite ] || exit 0
[ "$before_total" != 0 ] || { echo "nothing to rewrite"; exit 0; }

URL="$(g config remote.origin.url || true)"
[ -n "$URL" ] || die "mirror has no origin url (already rewritten? clone a fresh one)"
g for-each-ref --format='%(refname) %(objectname)' > "$MIRROR.refs-before.txt"
counts_before="$(ref_counts)"
HEAD_REF="$(g symbolic-ref HEAD)"
mkdir "$WORK/old" "$WORK/new"
# Through a file: under pipefail a complete archive piped into tar can read as failed (ASK-7854).
g archive -o "$WORK/old.tar" "$HEAD_REF"
tar -x -f "$WORK/old.tar" -C "$WORK/old"

# One regex per token, word-bounded like the guard; the same file rewrites blobs and messages.
python3 - "$TOK_LIST" "$REPLACEMENT" > "$WORK/replace.txt" <<'PY'
import re, sys
for t in open(sys.argv[1]).read().splitlines():
    print("regex:(?i)(?<![A-Za-z0-9])%s(?![A-Za-z0-9])==>%s" % (re.escape(t), sys.argv[2]))
PY
chmod 600 "$WORK/replace.txt"

# Rewrite ONLY the carrying commits and their descendants. Scar, first real run
# (2026-12-12): over --all, filter-repo strips every gpgsig, so a GitHub-signed merge from
# July that never held the token changed sha and 5744 of 6243 commits and 794 refs moved;
# its default pruning also dropped commits. D = token commits plus descendants; B = parents
# of D outside D. Every non-D commit a carrying ref reaches sits under some B, so
# "carrying refs ^B" is exactly D, and every other ref keeps its sha and signatures.
g rev-list --all --parents > "$WORK/parents.txt"
total_before=$(wc -l < "$WORK/parents.txt" | tr -d ' ')
python3 - "$WORK/parents.txt" "$MIRROR.old-commits.txt" "$WORK/D" "$WORK/B" <<'PY'
import sys
par = {}
kids = {}
for line in open(sys.argv[1]):
    c, *ps = line.split()
    par[c] = ps
    for p in ps:
        kids.setdefault(p, []).append(c)
d, todo = set(), [l.strip() for l in open(sys.argv[2]) if l.strip()]
while todo:
    c = todo.pop()
    if c not in d:
        d.add(c)
        todo.extend(kids.get(c, []))
b = {p for c in d for p in par.get(c, []) if p not in d}
open(sys.argv[3], "w").write("".join(x + "\n" for x in sorted(d)))
open(sys.argv[4], "w").write("".join("^" + x + "\n" for x in sorted(b)))
PY
# shellcheck disable=SC2046  # refnames and shas carry no whitespace
(cd "$MIRROR" && git-filter-repo --force --quiet --prune-empty never --prune-degenerate never \
  --replace-text "$WORK/replace.txt" --replace-message "$WORK/replace.txt" \
  --refs $(cat "$MIRROR.refs-carrying.txt" "$WORK/B"))

fail=0
counts_after="$(ref_counts)"
if [ "$counts_before" != "$counts_after" ]; then echo "FAIL: ref counts changed" >&2; fail=1; fi
total_after=$(g rev-list --all | wc -l | tr -d ' ')
if [ "$total_before" != "$total_after" ]; then echo "FAIL: commit count $total_before -> $total_after" >&2; fail=1; fi
changed=$(awk '$1 != $2' "$MIRROR/filter-repo/commit-map" | grep -c -v '^old' || true)
if [ "$changed" != "$(wc -l < "$WORK/D" | tr -d ' ')" ]; then
  echo "FAIL: $changed commits changed, expected $(wc -l < "$WORK/D" | tr -d ' ') (the carrying commits and descendants)" >&2; fail=1
fi
moved_refs="$(while read -r ref old; do [ "$(g rev-parse -q --verify "$ref" || true)" = "$old" ] || echo "$ref"; done \
  < "$MIRROR.refs-before.txt" | sort)"
if [ "$moved_refs" != "$(sort "$MIRROR.refs-carrying.txt")" ]; then
  echo "FAIL: the refs that moved are not exactly the refs that carry a token" >&2; fail=1
fi
echo "commits rewritten: $changed of $total_before; refs moved: $(printf '%s\n' "$moved_refs" | grep -c . || true)"
after_total=$(scan "$MIRROR.scan-after.txt" | tail -1)
cat "$MIRROR.scan-after.txt"
if [ "$after_total" != 0 ]; then echo "FAIL: $after_total token hits remain" >&2; fail=1; fi

# Tree proof: the new tip equals the old tip with only the token replaced.
g archive -o "$WORK/new.tar" "$HEAD_REF"
tar -x -f "$WORK/new.tar" -C "$WORK/new"
python3 - "$WORK/old" "$TOK_LIST" "$REPLACEMENT" <<'PY'
import os, re, sys
root, toks, rep = sys.argv[1], open(sys.argv[2]).read().splitlines(), sys.argv[3].encode()
pats = [re.compile(rb"(?<![A-Za-z0-9])" + re.escape(t.encode()) + rb"(?![A-Za-z0-9])", re.I) for t in toks]
for d, _s, fs in os.walk(root):
    for f in fs:
        p = os.path.join(d, f)
        if os.path.islink(p):
            continue
        b = open(p, "rb").read()
        n = b
        for r in pats:
            n = r.sub(rep, n)
        if n != b:
            open(p, "wb").write(n)
PY
if diff -r -q "$WORK/old" "$WORK/new" > "$WORK/tree.diff"; then
  echo "tree: new $HEAD_REF tip == old tip with tokens replaced"
else
  echo "FAIL: tree differs beyond the replacement ($(wc -l < "$WORK/tree.diff" | tr -d ' ') paths)" >&2; fail=1
fi

# Founder's push: every changed head and tag, each leased to the sha it had at clone time.
# refs/pull is read-only on GitHub; those go to GitHub Support with the old shas.
{
  echo "#!/usr/bin/env bash"
  echo "# Generated by history-rewrite-plan.sh. Force-pushes the verified rewrite of $URL."
  echo "set -euo pipefail"
  # --atomic: one refused lease refuses all, so GitHub never holds half a rewrite.
  printf 'git -C %q push --atomic %q' "$MIRROR" "$URL"
  while read -r ref old; do
    case "$ref" in refs/heads/*|refs/tags/*) ;; *) continue ;; esac
    new="$(g rev-parse -q --verify "$ref" || true)"
    [ -n "$new" ] && [ "$new" != "$old" ] && printf ' \\\n  --force-with-lease=%q %q' "$ref:$old" "$new:$ref"
  done < "$MIRROR.refs-before.txt"
  echo
} > "$MIRROR.push.sh"
chmod 700 "$MIRROR.push.sh"
grep -E '^refs/pull/' "$MIRROR.refs-carrying.txt" | awk -F/ '{print $3}' | sort -un > "$MIRROR.pull-numbers.txt" || true

# An unverified rewrite leaves no runnable push behind (PR #1115 review): the file is
# renamed, not executable, and stdout never calls it the founder's.
if [ "$fail" != 0 ]; then
  mv "$MIRROR.push.sh" "$MIRROR.push.UNVERIFIED.txt"; chmod 600 "$MIRROR.push.UNVERIFIED.txt"
  echo "REWRITE NOT VERIFIED: do not push (push commands kept for diagnosis only: $MIRROR.push.UNVERIFIED.txt)" >&2
  exit 1
fi
echo "== outputs"
echo "push script (founder runs it): $MIRROR.push.sh ($(grep -c -- '--force-with-lease' "$MIRROR.push.sh") refs)"
echo "old commit shas for GitHub Support: $MIRROR.old-commits.txt"
echo "PR numbers whose refs/pull carry them: $MIRROR.pull-numbers.txt ($(wc -l < "$MIRROR.pull-numbers.txt" | tr -d ' '))"
echo "REWRITE VERIFIED"
