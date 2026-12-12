#!/usr/bin/env bash
# test-history-rewrite-plan.sh (ASK-6264): history-rewrite-plan.sh on a synthetic repo.
# Every repo, mirror and token file lives in a temp dir; no live checkout is read.
# Red: --verify fails on an unrewritten mirror. Green: --rewrite verifies, the remote is
# untouched until the generated push script runs, and a moved ref makes the lease refuse.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$HERE/../history-rewrite-plan.sh"
T="$(mktemp -d)"; trap 'rm -r -f "$T"' EXIT
export KIPI_HISTORY_REWRITE_ROOT="$T/root"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
pass=0; failn=0
ok() { echo "PASS $1"; pass=$((pass + 1)); }
bad() { echo "FAIL $1"; failn=$((failn + 1)); }
# The script needs git-filter-repo; CI installs it (validate.yml, gates.yml). Without it every
# rewrite check below would read as a leak, so say what is missing instead (PR #1115 review).
command -v git-filter-repo >/dev/null || { echo "FATAL: git-filter-repo not on PATH (pip install git-filter-repo)"; exit 1; }
TOK=Zorblaxco

# Synthetic origin: the token in a blob, in a message, on a side branch and under a tag;
# "zorblaxcoish" is a longer word that must survive (word boundary).
git init -q -b main "$T/src"
cd "$T/src"
echo "keep zorblaxcoish and Zorblaxcoish and Publicterm" > keep.txt; git add .; git commit -q -m "base"
# The base is SIGNED (a gpgsig header, as on GitHub's merges). filter-repo strips signatures,
# so a rewrite over --all moved this token-free commit and every descendant (real run,
# 2026-12-12: 794 refs). It, and the token-free branch "other" off it, must keep their shas.
signed="$(printf 'tree %s\nauthor t <t@t> 1700000000 +0000\ncommitter t <t@t> 1700000000 +0000\ngpgsig -----BEGIN PGP SIGNATURE-----\n fake\n -----END PGP SIGNATURE-----\n\nbase\n' \
  "$(git rev-parse HEAD^{tree})" | git hash-object -t commit -w --stdin)"
git reset -q --soft "$signed"
git branch other; git checkout -q other; echo o > o.txt; git add .; git commit -q -m "other"; git checkout -q main
echo "case for $TOK here; instance zorblaxco too" > a.txt; git add .; git commit -q -m "add case for $TOK"
git tag v1
git commit -q --allow-empty -m "empty, must not be pruned"
git checkout -q -b side; echo "side $TOK" > b.txt; git add .; git commit -q -m "side"
git checkout -q main; echo "case for client here" > a.txt; git add .; git commit -q -m "scrub"
other_sha="$(git rev-parse other)"
git clone -q --bare "$T/src" "$T/remote.git"
# Publicterm is a token private-terms.json records as public: it must be left alone.
printf '# comment line\n%s\nPublicterm\n' "$TOK" > "$T/tokens"
echo '{"exclude": ["publicterm"]}' > "$T/terms.json"; export KIPI_PRIVATE_TERMS="$T/terms.json"
chmod 600 "$T/tokens"
remote_before="$(git -C "$T/remote.git" for-each-ref --format='%(objectname) %(refname)')"

# 1. refusals: a mirror outside the root, and a non-bare repo
mkdir -p "$T/root"
"$SCRIPT" --mirror "$T/remote.git" --tokens "$T/tokens" >/dev/null 2>&1
[ $? -eq 2 ] && ok "refuses a mirror outside the root" || bad "mirror outside root not refused"
git clone -q "$T/src" "$T/root/live"
"$SCRIPT" --mirror "$T/root/live" --tokens "$T/tokens" >/dev/null 2>&1
[ $? -eq 2 ] && ok "refuses a non-bare checkout" || bad "non-bare checkout not refused"

# 2. red: scan sees it, --verify fails on the unrewritten mirror
out="$("$SCRIPT" --clone "file://$T/remote.git" --tokens "$T/tokens" 2>&1)"
M="$(ls -d "$T"/root/remote-*.git | head -1)"
echo "$out" | grep -q "token#1 commits_with_blob=[1-9]" && ok "scan counts the token commits" || bad "scan missed: $out"
echo "$out" | grep -q -F "$TOK" && bad "scan output printed the token" || ok "scan output never prints the token"
"$SCRIPT" --mirror "$M" --tokens "$T/tokens" --verify >/dev/null 2>&1
[ $? -eq 1 ] && ok "red: --verify fails before the rewrite" || bad "--verify passed on an unrewritten mirror"

# 3. green: rewrite verifies, prints no token, pushes nothing
out="$("$SCRIPT" --mirror "$M" --tokens "$T/tokens" --rewrite 2>&1)"; rc=$?
[ $rc -eq 0 ] && echo "$out" | grep -q "REWRITE VERIFIED" && ok "rewrite verified" || bad "rewrite rc=$rc: $out"
echo "$out" | grep -q -F "$TOK" && bad "rewrite output printed the token" || ok "rewrite output never prints the token"
"$SCRIPT" --mirror "$M" --tokens "$T/tokens" --verify >/dev/null 2>&1
[ $? -eq 0 ] && ok "green: --verify passes after the rewrite" || bad "--verify fails after rewrite"
[ "$(git -C "$M" log --all -p | grep -c -i -w -F "$TOK")" = 0 ] && ok "log --all -p has 0 token lines, any case" || bad "token left in log -p"
[ "$(git -C "$M" show main:keep.txt)" = "keep zorblaxcoish and Zorblaxcoish and Publicterm" ] && ok "longer word and excluded term untouched" || bad "rewrite overreached"
git -C "$M" cat-file -e "$signed" 2>/dev/null && [ "$(git -C "$M" rev-parse other)" = "$other_sha" ] \
  && ok "signed token-free base and branch keep their shas" || bad "rewrite moved token-free history"
[ "$(git -C "$M" rev-list --all | wc -l)" = "$(git -C "$T/remote.git" rev-list --all | wc -l)" ] \
  && ok "commit count unchanged (nothing pruned)" || bad "rewrite pruned commits"
[ "$(git -C "$T/remote.git" for-each-ref --format='%(objectname) %(refname)')" = "$remote_before" ] \
  && ok "remote untouched: the script never pushes" || bad "remote changed before the push script ran"

# 4. lease: a ref that moved after the clone is refused, not overwritten
P="$M.push.sh"
[ "$(grep -c -- '--force-with-lease=refs/' "$P")" = 3 ] && ok "push script leases main, side and v1" || bad "push script: $(cat "$P")"
moved="$T/mover"; git clone -q "$T/remote.git" "$moved"
git -C "$moved" checkout -q side; echo x > "$moved/c.txt"; git -C "$moved" add .; git -C "$moved" commit -q -m late
git -C "$moved" push -q origin side
bash "$P" >/dev/null 2>&1
[ $? -ne 0 ] && ok "lease refuses a ref that moved after the clone" || bad "moved ref was overwritten"
[ "$(git -C "$T/remote.git" rev-parse main)" = "$(grep '^refs/heads/main ' "$M.refs-before.txt" | cut -d' ' -f2)" ] \
  && ok "atomic: one refused lease leaves every other ref unpushed" || bad "partial push: main moved while side was refused"

# 5. the push script lands the rewrite when nothing moved
git -C "$T/remote.git" update-ref refs/heads/side "$(grep '^refs/heads/side ' "$M.refs-before.txt" | cut -d' ' -f2)"
bash "$P" >/dev/null 2>&1 && ok "push script lands the rewrite" || bad "push script failed on an unmoved remote"
[ "$(git -C "$T/remote.git" log --all -p | grep -c -w -F "$TOK")" = 0 ] && ok "remote has 0 token lines after push" || bad "remote still carries the token"

# 6. a token in a ref name cannot be rewritten: verification fails and no runnable push is left
git init -q -b main "$T/src2"; echo x > "$T/src2/x.txt"; git -C "$T/src2" add .; git -C "$T/src2" commit -q -m x
git -C "$T/src2" branch "zorblaxco-case"; echo "$TOK" > "$T/src2/y.txt"; git -C "$T/src2" add .; git -C "$T/src2" commit -q -m y
git clone -q --bare "$T/src2" "$T/remote2.git"
"$SCRIPT" --clone "file://$T/remote2.git" --tokens "$T/tokens" --rewrite >/dev/null 2>&1; rc=$?
M2="$(ls -d "$T"/root/remote2-*.git | head -1)"
[ $rc -eq 1 ] && [ ! -e "$M2.push.sh" ] && [ -e "$M2.push.UNVERIFIED.txt" ] && [ ! -x "$M2.push.UNVERIFIED.txt" ] \
  && ok "unverified rewrite leaves no runnable push script" || bad "unverified rewrite rc=$rc left a push script"

# 7. a token the patch text hides (Codex on PR #1115): added only inside a merge, only between
# underscores, or only in a binary blob. Each repo holds that one occurrence, so a blind
# verifier says "0" and the rewrite says "nothing to rewrite" while the token stays readable.
hidden() {  # $1 name; the caller's commands build $T/$1 after this
  git init -q -b main "$T/$1"; echo x > "$T/$1/x.txt"; git -C "$T/$1" add .; git -C "$T/$1" commit -q -m x
}
hidden merge
git -C "$T/merge" checkout -q -b b; echo b > "$T/merge/b.txt"; git -C "$T/merge" add .; git -C "$T/merge" commit -q -m b
git -C "$T/merge" checkout -q main; echo m > "$T/merge/m.txt"; git -C "$T/merge" add .; git -C "$T/merge" commit -q -m m
git -C "$T/merge" merge -q --no-ff --no-commit b; echo "$TOK" > "$T/merge/e.txt"; git -C "$T/merge" add .
git -C "$T/merge" commit -q -m merge
hidden under; echo "_${TOK}_" > "$T/under/u.md"; git -C "$T/under" add .; git -C "$T/under" commit -q -m u
hidden binary; printf '\000%s\000' "$TOK" > "$T/binary/b.dat"; git -C "$T/binary" add .; git -C "$T/binary" commit -q -m b
for r in merge under binary; do
  git clone -q --bare "$T/$r" "$T/$r-o.git"
  "$SCRIPT" --clone "file://$T/$r-o.git" --tokens "$T/tokens" >/dev/null 2>&1
  Mh="$(ls -d "$T"/root/$r-o-*.git | head -1)"
  "$SCRIPT" --mirror "$Mh" --tokens "$T/tokens" --verify >/dev/null 2>&1
  [ $? -eq 1 ] && ok "$r: --verify sees the hidden token" || bad "$r: --verify passed with the token present"
  out="$("$SCRIPT" --mirror "$Mh" --tokens "$T/tokens" --rewrite 2>&1)"; rc=$?
  if [ "$r" = binary ]; then
    # filter-repo's --replace-text skips any blob with a NUL byte, so this one cannot be
    # rewritten: the run must refuse and leave no runnable push.
    [ $rc -eq 1 ] && [ ! -e "$Mh.push.sh" ] && ok "binary: unrewritable token refuses, no push script" \
      || bad "binary: rc=$rc with the token left in a binary blob"
    continue
  fi
  [ $rc -eq 0 ] && echo "$out" | grep -q "REWRITE VERIFIED" && ok "$r: rewrite verified" || bad "$r: rewrite rc=$rc: $(echo "$out" | tail -3)"
  [ -z "$(git -C "$Mh" rev-list --all --objects | cut -d' ' -f1 | git -C "$Mh" cat-file --batch | grep -a -i -F "$TOK")" ] \
    && ok "$r: no reachable object holds the token" || bad "$r: token still in a reachable object"
done

echo "passed=$pass failed=$failn"
[ "$failn" -eq 0 ]
