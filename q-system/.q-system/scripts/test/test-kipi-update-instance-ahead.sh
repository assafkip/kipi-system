#!/usr/bin/env bash
# The updater names every file it would overwrite whose instance copy the
# skeleton never shipped, before it writes anything, and refuses on demand.
#
# 2026-09-06, three times in one day: the fleet sync replaced consulting's
# voiceloop engine (extra modules), its voice-stop-gate.py (five extra defs) and
# its calibrated voice-lint BANNED_WORDS (two entries removed after measuring
# the founder's corpus), and each time the instance's own gate went red only
# after the rsync had landed. The dry run listed those files as ordinary
# changes. sp-1ad08728.
#
# "Ahead" is the shipped-blob question (fleet_authored_blob): bytes equal to
# ANY skeleton version of the path are never ahead. So a skeleton with history
# is part of the fixture: a file whose instance copy equals the skeleton's
# OLDER version must stay quiet, or the report is a diff wearing a better name.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
fail() { echo "FAIL: $1" >&2; exit 1; }
G() { git -c user.email=t@t.t -c user.name=test -c commit.gpgsign=false "$@"; }

# ------------------------------------------------------------------ the fixture
# Skeleton with TWO commits, so "older shipped version" exists, and one clean
# instance carrying: an extra def in a synced .py (ahead), an edited list
# (ahead), a file at the skeleton's OLDER version (not ahead), an edited
# plugin file (ahead) and an edited rule (ahead).
build() {
  local work="$1" sk="$work/skel" inst="$work/inst"
  mkdir -p "$sk/q-system/.q-system/scripts" "$sk/q-system/.q-system/state" \
           "$sk/q-system/hooks" "$sk/plugins/demo" "$sk/.claude/rules"
  for f in kipi-update.sh kipi-update-preserve-scan.py kipi-update-deletion-guard.py \
           kipi-update-instance-ahead.py kipi-update-shipped-blobs.py validate-separation.py; do
    cp "$ROOT/$f" "$sk/$f"
  done
  for f in propagation-leak-gate.py containment-targets.py fleet-replica-divergence.py skeleton_bytes.py \
           instance-mirror-push.py; do
    if [ -f "$ROOT/q-system/.q-system/scripts/$f" ]; then
      cp "$ROOT/q-system/.q-system/scripts/$f" "$sk/q-system/.q-system/scripts/$f"
    fi
  done
  cp "$ROOT/q-system/hooks/auto-commit.py" "$sk/q-system/hooks/auto-commit.py"
  cat > "$sk/q-system/.q-system/state/propagation-leak-baseline.json" <<'JSON'
{
  "schema_version": 1,
  "blocking_classes": ["case_proof_gap", "client_identity", "dated_interaction",
                       "pricing", "relationship", "source_identity",
                       "sourced_interaction"],
  "classifier_sha256": null,
  "entries": []
}
JSON
  # v1 of everything the instance will diverge on.
  printf 'skeleton v1\n' > "$sk/q-system/tracked.md"
  printf 'def shipped():\n    return 1\n' > "$sk/q-system/.q-system/scripts/gate.py"
  printf 'alpha\nbeta\ngamma\n' > "$sk/q-system/.q-system/scripts/calibrated.txt"
  printf 'plugin v1\n' > "$sk/plugins/demo/content.txt"
  printf '# demo rule v1\n' > "$sk/.claude/rules/demo.md"
  ( cd "$sk" && G init -q -b main && G add -A -f && G commit -qm skel-v1 )
  # v2 = skeleton HEAD, the version the sync delivers.
  printf 'skeleton v2\n' > "$sk/q-system/tracked.md"
  printf 'def shipped():\n    return 2\n' > "$sk/q-system/.q-system/scripts/gate.py"
  printf 'alpha\nbeta\ngamma\ndelta\n' > "$sk/q-system/.q-system/scripts/calibrated.txt"
  printf 'plugin v2\n' > "$sk/plugins/demo/content.txt"
  printf '# demo rule v2\n' > "$sk/.claude/rules/demo.md"
  ( cd "$sk" && G add -A -f && G commit -qm skel-v2 )
  printf '{"instances":[{"name":"testinst","path":"%s","subtree_prefix":"q-system","type":"subtree"}]}\n' \
    "$inst" > "$sk/instance-registry.json"

  mkdir -p "$inst/q-system/.q-system/scripts" "$inst/plugins/demo" "$inst/.claude/rules"
  # NOT ahead: the skeleton's older version, byte for byte.
  printf 'skeleton v1\n' > "$inst/q-system/tracked.md"
  # Ahead: skeleton v2 plus a def the skeleton never shipped.
  printf 'def shipped():\n    return 2\n\ndef founder_only():\n    return True\n' \
    > "$inst/q-system/.q-system/scripts/gate.py"
  # Ahead: the calibrated list, one entry removed.
  printf 'alpha\ngamma\ndelta\n' > "$inst/q-system/.q-system/scripts/calibrated.txt"
  # Ahead: a plugin file edited in the instance.
  printf 'plugin v2 with a local fix\n' > "$inst/plugins/demo/content.txt"
  # Ahead: a rule edited in the instance.
  printf '# demo rule v2, tuned here\n' > "$inst/.claude/rules/demo.md"
  ( cd "$inst" && G init -q -b main && G add -A -f && G commit -qm inst )
}

expect_report() {
  local out="$1"
  grep -q 'instance ahead: q-system/.q-system/scripts/gate.py (+defs: founder_only)' "$out" || \
    fail "the extra def is not named: $(grep 'instance ahead' "$out" || echo none)"
  grep -q 'instance ahead: q-system/.q-system/scripts/calibrated.txt (1 hunk)' "$out" || \
    fail "the edited list is not named with its hunk count: $(grep 'instance ahead' "$out" || echo none)"
  grep -q 'instance ahead: plugins/demo/content.txt (1 hunk)' "$out" || \
    fail "the edited plugin file is not named: $(grep 'instance ahead' "$out" || echo none)"
  grep -q 'instance ahead: .claude/rules/demo.md (1 hunk)' "$out" || \
    fail "the edited rule is not named: $(grep 'instance ahead' "$out" || echo none)"
  if grep -q 'instance ahead: q-system/tracked.md' "$out"; then
    fail "a file at the skeleton's OLDER version was reported ahead; the check is a diff, not the shipped-blob question"
  fi
  grep -q 'INSTANCE AHEAD OF SKELETON (4 file(s)' "$out" || \
    fail "the summary does not repeat the report with the right count: $(grep -A5 'Summary' "$out")"
  grep -q -- '- testinst: q-system/.q-system/scripts/gate.py (+defs: founder_only)' "$out" || \
    fail "the summary line does not name the instance and the file: $(grep -A8 'Summary' "$out")"
}

# ------------------------------------------------------------------ property 1
assert_the_dry_run_names_every_ahead_file_and_only_those() {
  local work sk; work="$(mktemp -d)"; sk="$work/skel"
  build "$work"
  bash "$sk/kipi-update.sh" --dry-run >"$work/out" 2>&1 || true
  expect_report "$work/out"
  # ASK-5855 (PR #911 review): the per-file fallback prints the same report, so
  # only its WARN tells a silent slide back to the 45x slower path apart.
  if grep -q 'batch instance-ahead filter failed' "$work/out"; then
    fail "the batch instance-ahead filter failed and the scan fell back to per-file checks"
  fi
  echo "PASS: the dry run names the four ahead files with defs or hunks, stays quiet on the older shipped version, and repeats them in the summary"
}

# ------------------------------------------------------------------ property 2
assert_the_refuse_flag_abandons_before_any_commit_or_write() {
  local work sk inst; work="$(mktemp -d)"; sk="$work/skel"; inst="$work/inst"
  build "$work"
  bash "$sk/kipi-update.sh" --refuse-instance-ahead >"$work/out" 2>&1 || true
  grep -q 'refusing (--refuse-instance-ahead)' "$work/out" || \
    fail "the flag did not refuse: $(tail -n 15 "$work/out")"
  grep -q 'Failed:  1' "$work/out" || fail "a refused instance was not counted as failed: $(tail -n 8 "$work/out")"
  [ "$(G -C "$inst" log -1 --format=%s)" = "inst" ] || fail "a refusal left a commit behind: $(G -C "$inst" log --format=%s)"
  G -C "$inst" diff --cached --quiet || fail "a refusal left something staged"
  G -C "$inst" diff --quiet || fail "a refusal left the working tree modified"
  grep -q 'founder_only' "$inst/q-system/.q-system/scripts/gate.py" || fail "a refusal overwrote the ahead file"
  expect_report "$work/out"
  echo "PASS: --refuse-instance-ahead abandons the instance before the pre-sync commit: nothing staged, nothing written, report still printed"
}

# ------------------------------------------------------------------ property 3
assert_without_the_flag_the_sync_lands_and_the_summary_still_says_so() {
  local work sk inst; work="$(mktemp -d)"; sk="$work/skel"; inst="$work/inst"
  build "$work"
  bash "$sk/kipi-update.sh" >"$work/out" 2>&1 || true
  grep -q 'Updated: 1' "$work/out" || fail "the default did not sync: $(tail -n 15 "$work/out")"
  expect_report "$work/out"
  # The documented effect of continuing: the skeleton's copy lands.
  if grep -q 'founder_only' "$inst/q-system/.q-system/scripts/gate.py"; then
    fail "the sync ran but the ahead file kept its instance content; the report described a run that did not happen"
  fi
  echo "PASS: without the flag the sync lands, the report still names every ahead file, and the summary repeats it"
}

# ------------------------------------------------------------------ property 4
# The mutant: make fleet_authored_blob answer "shipped" for everything. The
# report must go silent; if it does not, the scan is not asking the shipped-blob
# question and property 1 was passing for another reason.
assert_the_report_depends_on_the_shipped_blob_check() {
  local work sk; work="$(mktemp -d)"; sk="$work/skel"
  build "$work"
  python3 - "$sk/kipi-update.sh" <<'PY'
import sys
path = sys.argv[1]
text = open(path, encoding="utf-8").read()
needle = "while IFS='|' read -r name path prefix itype declared; do"
assert text.count(needle) == 1, "main loop header moved; update the mutant"
# ASK-5855: the scan asks the batch filter first and fleet_authored_blob only on
# its fallback path, so "everything shipped" is forced on both.
text = text.replace(needle, "fleet_authored_blob() { return 0; }\n"
                    "instance_ahead_batch_filter() { cat >/dev/null; }\n" + needle)
open(path, "w", encoding="utf-8").write(text)
PY
  bash "$sk/kipi-update.sh" --dry-run >"$work/out" 2>&1 || true
  if grep -q 'instance ahead:' "$work/out"; then
    fail "with fleet_authored_blob forced to 'shipped', the report still named files; the scan is not using the shipped-blob check"
  fi
  echo "PASS: forcing every blob to read as shipped silences the report (the shipped-blob check is load-bearing)"
}

# ------------------------------------------------------------------ property 5
# ASK-2901 (engine parity). The voiceloop engine flows skeleton -> instance.
# consulting's copy is the exporter's source, but every change there is a CARRY of
# a skeleton commit, so an instance copy the skeleton never shipped is work the
# rsync is about to destroy (the roll-back scar of 2026-09-06). The report above
# is advisory and the fleet jobs run without --refuse-instance-ahead, so the
# engine path refuses on its own. A deliberately narrow refusal: the other ahead
# files in the fixture (property 3) still land.
# v1 and v2 differ in SIZE on purpose: rsync's quick check skips a same-size,
# same-second file, so same-length versions made the "behind" case look like a
# sync that never wrote (measured while building this, 2026-11-18).
add_voiceloop() {
  local work="$1" mode="$2" sk="$work/skel" inst="$work/inst"
  mkdir -p "$sk/plugins/kipi-core/voiceloop" "$inst/plugins/kipi-core/voiceloop"
  printf 'RULE = 1  # first shipped\n' > "$sk/plugins/kipi-core/voiceloop/engine.py"
  ( cd "$sk" && G add -A -f plugins && G commit -qm vl-v1 )
  printf 'RULE = 2\n' > "$sk/plugins/kipi-core/voiceloop/engine.py"
  ( cd "$sk" && G add -A -f plugins && G commit -qm vl-v2 )
  if [ "$mode" = ahead ]; then
    printf 'RULE = 2\nLOCAL_FIX = True\n' > "$inst/plugins/kipi-core/voiceloop/engine.py"
  else
    printf 'RULE = 1  # first shipped\n' > "$inst/plugins/kipi-core/voiceloop/engine.py"
  fi
  ( cd "$inst" && G add -A -f plugins && G commit -qm inst-vl )
}

assert_an_ahead_engine_file_refuses_without_any_flag() {
  local work sk inst; work="$(mktemp -d)"; sk="$work/skel"; inst="$work/inst"
  build "$work"; add_voiceloop "$work" ahead
  bash "$sk/kipi-update.sh" >"$work/out" 2>&1 || true
  grep -q 'voiceloop engine' "$work/out" || fail "an ahead engine file did not refuse: $(tail -n 12 "$work/out")"
  grep -q 'Failed:  1' "$work/out" || fail "the refused instance was not counted failed"
  [ "$(G -C "$inst" log -1 --format=%s)" = "inst-vl" ] || fail "the refusal left a commit behind"
  grep -q 'LOCAL_FIX' "$inst/plugins/kipi-core/voiceloop/engine.py" || fail "the refusal still overwrote the engine file"
  echo "PASS: an engine file ahead of the skeleton abandons the instance with no flag, nothing written"
}

assert_a_behind_engine_file_still_syncs() {
  local work sk inst; work="$(mktemp -d)"; sk="$work/skel"; inst="$work/inst"
  build "$work"; add_voiceloop "$work" older
  bash "$sk/kipi-update.sh" >"$work/out" 2>&1 || true
  grep -q 'Updated: 1' "$work/out" || fail "a BEHIND engine file blocked the sync: $(tail -n 12 "$work/out")"
  grep -q 'RULE = 2' "$inst/plugins/kipi-core/voiceloop/engine.py" || fail "the behind engine file did not receive the skeleton copy: $(cat "$inst/plugins/kipi-core/voiceloop/engine.py")"
  echo "PASS: an engine file at an older skeleton version (behind, not ahead) still syncs"
}

# Codex P1 on PR 836: a tracked instance-only engine file is a deletion record.
assert_an_instance_only_engine_file_refuses_instead_of_being_deleted() {
  local work sk inst; work="$(mktemp -d)"; sk="$work/skel"; inst="$work/inst"
  build "$work"; add_voiceloop "$work" older
  printf 'local rules\n' > "$inst/plugins/kipi-core/voiceloop/new-rules.txt"
  ( cd "$inst" && G add -A -f plugins && G commit -qm inst-only )
  bash "$sk/kipi-update.sh" >"$work/out" 2>&1 || true
  grep -q 'voiceloop engine' "$work/out" || fail "an instance-only engine file did not refuse: $(tail -n 12 "$work/out")"
  [ -f "$inst/plugins/kipi-core/voiceloop/new-rules.txt" ] || fail "the instance-only engine file was deleted"
  echo "PASS: a tracked instance-only engine file refuses the sync instead of being deleted"
}

# Round 2 review of PR 836: a file the skeleton SHIPPED and later removed holds
# bytes the skeleton once shipped, so its deletion must propagate, not refuse.
assert_a_shipped_then_removed_engine_file_still_propagates() {
  local work sk inst; work="$(mktemp -d)"; sk="$work/skel"; inst="$work/inst"
  build "$work"; add_voiceloop "$work" older
  printf 'LEGACY = True\n' > "$sk/plugins/kipi-core/voiceloop/legacy.py"
  ( cd "$sk" && G add -A -f plugins && G commit -qm vl-legacy )
  printf 'LEGACY = True\n' > "$inst/plugins/kipi-core/voiceloop/legacy.py"
  ( cd "$inst" && G add -A -f plugins && G commit -qm inst-legacy )
  ( cd "$sk" && G rm -q plugins/kipi-core/voiceloop/legacy.py && G commit -qm vl-remove-legacy )
  bash "$sk/kipi-update.sh" >"$work/out" 2>&1 || true
  if grep -q 'voiceloop engine' "$work/out"; then
    fail "a skeleton-intended deletion refused the sync: $(grep -m2 'instance ahead\|voiceloop engine' "$work/out")"
  fi
  [ ! -f "$inst/plugins/kipi-core/voiceloop/legacy.py" ] || fail "the shipped-then-removed file was not deleted by the sync"
  echo "PASS: a skeleton-shipped, later-removed engine file is deleted by the sync, not refused"
}

# A squash merge leaves the pull request's own blobs unreachable from the fan-out ref, so
# an instance that got the engine from that branch read as ahead of the skeleton (ASK-8119).
# The proof is a MERGED pull request, never "some ref in this clone holds the bytes": the
# clone also holds open and rejected pull requests, work branches and stashes.
# $2 = merged | open | branch: what became of the branch that holds the bytes.
make_an_engine_blob_on_a_branch() {
  local work="$1" fate="$2" sk="$1/skel" inst="$1/inst"
  build "$work"; add_voiceloop "$work" older
  ( cd "$sk" && G checkout -q -b carried
    printf 'RULE = 2\nCARRIED = True\n' > plugins/kipi-core/voiceloop/engine.py
    G add -A -f plugins && G commit -qm carried
    G checkout -q main
    [ "$fate" = "branch" ] || { G update-ref refs/remotes/pr/7 carried; G branch -q -D carried; }
    [ "$fate" != "merged" ] || G -c user.email=noreply@github.com commit -q --allow-empty -m 'Carry the engine (#7)' )
  printf 'RULE = 2\nCARRIED = True\n' > "$inst/plugins/kipi-core/voiceloop/engine.py"
  ( cd "$inst" && G add -A -f plugins && G commit -qm inst-carried )
}

engine_is_refused() { grep -q 'voiceloop engine in this instance is ahead' "$1"; }

assert_an_engine_file_from_a_merged_pull_request_syncs() {
  local work; work="$(mktemp -d)"
  make_an_engine_blob_on_a_branch "$work" merged
  bash "$work/skel/kipi-update.sh" --dry-run >"$work/out" 2>&1 || true
  if engine_is_refused "$work/out"; then
    fail "an engine file the skeleton shipped from a merged pull request was refused"
  fi
  grep -q 'Updated: 1' "$work/out" || fail "the instance did not reach the sync: $(tail -5 "$work/out")"
  echo "PASS: an engine file from a merged pull request is not ahead"
}

assert_an_engine_file_from_an_unmerged_branch_is_refused() {
  local work fate
  for fate in open branch; do
    work="$(mktemp -d)"
    make_an_engine_blob_on_a_branch "$work" "$fate"
    bash "$work/skel/kipi-update.sh" --dry-run >"$work/out" 2>&1 || true
    engine_is_refused "$work/out" || \
      fail "an engine file that only an unmerged branch ($fate) holds was treated as shipped"
  done
  echo "PASS: an engine file on an open pull request or a work branch is still refused"
}

# A deletion takes the only copy, so a merged pull request is no proof for it.
assert_an_engine_file_is_never_deleted_on_a_pull_requests_word() {
  local work; work="$(mktemp -d)"
  build "$work"; add_voiceloop "$work" older
  ( cd "$work/skel" && G checkout -q -b carried
    printf 'EXTRA = 1\n' > plugins/kipi-core/voiceloop/extra.py
    G add -A -f plugins && G commit -qm carried && G checkout -q main
    G update-ref refs/remotes/pr/7 carried
    G -c user.email=noreply@github.com commit -q --allow-empty -m 'Carry the engine (#7)' )
  printf 'EXTRA = 1\n' > "$work/inst/plugins/kipi-core/voiceloop/extra.py"
  ( cd "$work/inst" && G add -A -f plugins && G commit -qm inst-extra )
  bash "$work/skel/kipi-update.sh" --dry-run >"$work/out" 2>&1 || true
  engine_is_refused "$work/out" || fail "an instance-only engine file would be deleted"
  echo "PASS: an instance-only engine file is refused, also when a merged pull request once held it"
}

# ASK-6783. The updater commits the sync to the running checkout and, until
# this, nothing carried it to origin: consulting's 2026-12-13 syncs (0cab2f4d,
# d4e6ee3c, a722264e) went straight onto its checkout's main, skipped review
# and CI, and broke every Stop there (ASK-7042). The carry must reach origin as
# a branch plus a PR, never as a push to main, and carry only updater paths.
# gh is a stub on PATH that records its calls; the origin is a local bare repo.
assert_the_sync_is_carried_to_origin_through_a_pr_not_main() {
  local work sk inst origin main_before branch
  work="$(mktemp -d)"; sk="$work/skel"; inst="$work/inst"; origin="$work/origin.git"
  build "$work"
  G init -q --bare -b main "$origin"
  mkdir -p "$sk/q-system/.q-system"
  printf 'name: project road\n' > "$sk/q-system/.q-system/project-road.yml"
  G -C "$sk" add q-system/.q-system/project-road.yml && G -C "$sk" commit -qm road-template
  # Round 2: a tracked file in an instance-owned subtree, dirty at sync time,
  # is swept into the sync commit by its `git add -u`; it must not be carried.
  mkdir -p "$inst/q-system/canonical"
  printf 'client list v1\n' > "$inst/q-system/canonical/client.md"
  G -C "$inst" add q-system/canonical && G -C "$inst" commit -qm "seed canonical (ASK-3)"
  # A synced file nobody edited: origin holds the skeleton's own older version of it.
  # The length changes with each version: rsync skips a same-size file written in the
  # same second, and a fixture writes them all in one.
  for v in 1 2+; do
    printf 'skeleton v%s\n' "$v" > "$sk/q-system/.q-system/scripts/steady.txt"
    G -C "$sk" add -A -f && G -C "$sk" commit -qm "steady v$v"
  done
  printf 'skeleton v1\n' > "$inst/q-system/.q-system/scripts/steady.txt"
  # settings.json is generated per instance, so the skeleton never holds these bytes.
  mkdir -p "$inst/.claude" "$sk/.claude"
  printf '{"model": "instance"}\n' > "$inst/.claude/settings.json"
  printf '{}\n' > "$sk/.claude/settings.json"
  cp "$ROOT/kipi-settings-merge.py" "$sk/kipi-settings-merge.py"
  printf '{"env": {"FROM_TEMPLATE": "1"}, "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "true"}]}]}}\n' > "$sk/settings-template.json"
  G -C "$sk" add -A -f && G -C "$sk" commit -qm "settings"
  G -C "$inst" add -A -f && G -C "$inst" commit -qm "seed steady (ASK-3)"
  G -C "$inst" remote add origin "$origin"
  G -C "$inst" push -q -u origin main
  # A case branch, never pushed, in a checkout that never recorded the default branch.
  G -C "$inst" checkout -q --no-track -b case
  # Founder work on the same checkout, not on origin: it must never ride along.
  printf 'founder notes\n' > "$inst/notes.md"
  G -C "$inst" add notes.md && G -C "$inst" commit -qm "founder notes (ASK-1)"
  # PR #1170 round 1: a system-state commit shares the "fleet updater" prefix,
  # and a later session commit edits the same file. Neither may ride along.
  # Under the prefix, where the real producer writes it (round 2 caught the
  # first version of this fixture sitting at the root, outside every scope).
  mkdir -p "$inst/q-system/memory"
  printf 'week 1\n' > "$inst/q-system/memory/weekly.md"
  G -C "$inst" add q-system/memory && G -C "$inst" commit -qm \
    "chore: commit system-written state before skeleton sync [no-issue: fleet updater system-state commit]"
  printf 'week 1\nclient secret\n' > "$inst/q-system/memory/weekly.md"
  G -C "$inst" commit -qam "chore: update session memory"
  # A founder edit to a path the sync then overwrites: left out, not carried.
  printf 'plugin v2 with a local fix\nand a founder line\n' > "$inst/plugins/demo/content.txt"
  G -C "$inst" commit -qam "founder plugin fix (ASK-2)"
  printf 'client list v1\nCLIENT: Acme retainer\n' > "$inst/q-system/canonical/client.md"
  main_before="$(G -C "$origin" rev-parse main)"
  mkdir -p "$work/bin"
  cat > "$work/bin/gh" <<GH
#!/usr/bin/env bash
echo "\$*" >> "$work/gh.log"
if [ "\$1 \$2" = "pr list" ]; then
  [ -f "$work/gh.pr" ] && echo "https://example.invalid/pr/1"
  exit 0
fi
if [ "\$1" = "api" ] && [ -f "$work/gh.vis" ]; then cat "$work/gh.vis"; exit 0; fi
if [ "\$1 \$2" = "pr create" ]; then touch "$work/gh.pr"; echo "https://example.invalid/pr/1"; exit 0; fi
exit 1
GH
  chmod +x "$work/bin/gh"
  # q-system/ is synced from HEAD, so an edit nobody committed may not reach a project (PR 1977, round 1).
  printf 'not committed\n' >> "$sk/q-system/.q-system/project-road.yml"
  PATH="$work/bin:$PATH" bash "$sk/kipi-update.sh" >"$work/out" 2>&1 || true
  grep -q 'Updated: 1' "$work/out" || fail "the sync did not land, so the carry was never reached: $(tail -n 15 "$work/out")"
  [ "$(G -C "$origin" rev-parse main)" = "$main_before" ] || fail "the carry pushed to origin main; it must go through a PR"
  branch="$(G -C "$origin" for-each-ref --format='%(refname:short)' 'refs/heads/kipi-sync/*')"
  [ "$branch" = "kipi-sync/main" ] || fail "expected one kipi-sync/main branch, got '$branch': $(grep -i 'carry' "$work/out" || echo 'no carry line')"
  # steady.txt: origin held the skeleton's own older version, so the sync is carried.
  [ "$(G -C "$origin" rev-parse "$branch:q-system/.q-system/scripts/steady.txt")" = "$(G -C "$sk" rev-parse "HEAD:q-system/.q-system/scripts/steady.txt")" ] || \
    fail "the carry branch does not hold the skeleton's synced steady.txt: $(grep -i 'carry\|skeleton_bytes' "$work/out")"
  [ "$(G -C "$origin" rev-parse "$branch:.github/workflows/road.yml")" = \
    "$(G -C "$sk" rev-parse HEAD:q-system/.q-system/project-road.yml)" ] || fail "the carry did not add the road template"
  # gate.py: origin holds a def the skeleton never shipped (ASK-7575). Consulting PR #1086
  # put the skeleton's version over 16 such files. It stays, and the line names it.
  [ "$(G -C "$origin" rev-parse "$branch:q-system/.q-system/scripts/gate.py")" = \
    "$(G -C "$origin" rev-parse "main:q-system/.q-system/scripts/gate.py")" ] || \
    fail "the carry put the skeleton's gate.py over an edit merged on origin"
  grep -q "port the edit to the skeleton: .*q-system/.q-system/scripts/gate.py" "$work/out" || \
    fail "the left-out edit is not named: $(grep 'sync carry' "$work/out")"
  # settings.json: carried as this instance generated it, never named as an edit to port.
  [ "$(G -C "$inst" rev-parse HEAD:.claude/settings.json)" != "$(G -C "$origin" rev-parse main:.claude/settings.json)" ] || \
    fail "fixture: the sync did not regenerate settings.json, so this proves nothing"
  [ "$(G -C "$origin" rev-parse "$branch:.claude/settings.json")" = "$(G -C "$inst" rev-parse HEAD:.claude/settings.json)" ] || \
    fail "the carry dropped the regenerated settings.json"
  if grep "port the edit to the skeleton" "$work/out" | grep -q "settings.json"; then
    fail "the generated settings.json is named as an edit to port"
  fi
  [ "$(G -C "$origin" rev-parse "$branch^")" = "$main_before" ] || fail "the carry branch is not cut from origin main"
  if G -C "$origin" cat-file -e "$branch:notes.md" 2>/dev/null; then
    fail "the founder's own commit rode along on the carry branch"
  fi
  # Committed after the push, so origin main never had it.
  if G -C "$origin" cat-file -e "$branch:q-system/memory/weekly.md" 2>/dev/null; then
    fail "system-state and session-memory content rode along on the carry branch"
  fi
  [ "$(G -C "$origin" show "$branch:q-system/canonical/client.md")" = "client list v1" ] || \
    fail "a dirty instance-owned file swept into the sync commit was carried"
  [ "$(G -C "$origin" rev-parse "$branch:plugins/demo/content.txt")" = \
    "$(G -C "$origin" rev-parse "main:plugins/demo/content.txt")" ] || \
    fail "a synced path a founder commit also touched was carried"
  grep -q 'sync carry: left out 2 synced path' "$work/out" || fail "the left-out path is not reported: $(grep 'sync carry' "$work/out")"
  grep -q -- "pr create --base main --head $branch" "$work/gh.log" || \
    fail "no PR was opened for $branch: $(cat "$work/gh.log" 2>/dev/null || echo 'gh never called')"
  grep -q 'road\.yml.*commit statuses' "$work/gh.log" || fail "the sync PR does not tell of the workflow it adds"
  grep -q 'SYNC CARRY PR OPENED' "$work/out" || fail "the summary does not name the opened carry"
  # Re-run with nothing new: same branch tip, no second PR.
  local tip1; tip1="$(G -C "$origin" rev-parse "$branch")"
  PATH="$work/bin:$PATH" bash "$sk/kipi-update.sh" >"$work/out2" 2>&1 || true
  [ "$(G -C "$origin" rev-parse "$branch")" = "$tip1" ] || fail "a re-run with nothing new moved the carry branch"
  G clone -q "$origin" "$work/editor"
  mkdir -p "$work/editor/.github/workflows"
  printf 'name: project edit\n' > "$work/editor/.github/workflows/road.yml"
  # main also got a hook of the project's own after the case branch was cut (the last read of PR 1968).
  printf '{"model": "instance", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "python3 main-only.py"}]}]}}\n' > "$work/editor/.claude/settings.json"
  G -C "$work/editor" add .claude/settings.json .github/workflows/road.yml && G -C "$work/editor" commit -qm "project road edit"
  G -C "$work/editor" push -q origin main && G -C "$inst" fetch -q origin main
  G -C "$inst" remote set-head origin main   # from here the recorded default branch answers
  # Round 1: the skeleton moves between two daily runs. The same branch must
  # fast-forward and the open PR be reused, not a second branch and PR.
  # ASK-8339: the hourly job had GitHub merge main into the carry ("update branch"). GitHub commits that merge itself;
  # two projects got no sync after one, "next run retries" on every run.
  G -C "$origin" update-ref "refs/heads/$branch" "$(printf "Merge branch 'main' into $branch\n" |
    GIT_COMMITTER_NAME=GitHub G -C "$origin" commit-tree "$branch^{tree}" -p "$branch" -p main)"
  printf 'skeleton v3++\n' > "$sk/q-system/.q-system/scripts/steady.txt"
  ( cd "$sk" && G commit -qam skel-v3 )
  PATH="$work/bin:$PATH" bash "$sk/kipi-update.sh" >"$work/out3" 2>&1 || true
  [ "$(G -C "$origin" for-each-ref --format='%(refname:short)' 'refs/heads/kipi-sync/*' | wc -l | tr -d ' ')" = "1" ] || \
    fail "a moved skeleton made a second carry branch: $(G -C "$origin" for-each-ref 'refs/heads/kipi-sync/*')"
  [ "$(G -C "$origin" show "$branch:q-system/.q-system/scripts/steady.txt")" = "skeleton v3++" ] || \
    fail "the carry branch did not take the newer sync: $(grep 'sync carry' "$work/out3")"
  [ "$(G -C "$origin" show "$branch:.github/workflows/road.yml")" = "name: project edit" ] || \
    fail "the carry replaced the project's own road judge"
  G -C "$origin" show "$branch:.claude/settings.json" > "$work/carried.json"
  [ "$(grep -c 'main-only.py\|FROM_TEMPLATE' "$work/carried.json")" = 2 ] || \
    fail "the carry of a case branch took a hook out of main's settings.json: $(cat "$work/carried.json")"
  grep -q 'port the edit to the skeleton: .*\.github/workflows/road\.yml' "$work/out3" || \
    fail "the project's road judge is not named as left out: $(grep 'sync carry' "$work/out3")"
  G -C "$origin" merge-base --is-ancestor "$tip1" "$branch" || fail "the carry branch was rewritten, not fast-forwarded"
  [ "$(grep -c 'pr create' "$work/gh.log")" = "1" ] || fail "a re-run opened a second PR: $(cat "$work/gh.log")"
  grep -q 'updated the open PR' "$work/out3" || fail "the re-run did not reuse the open PR: $(grep 'sync carry' "$work/out3")"
  # Round 2 minor: a human commit pushed onto the open carry PR is never
  # overwritten by the next run. A merge of main made by hand is one too (PR #2011 round 1).
  local tip3 human
  tip3="$(G -C "$origin" rev-parse "$branch")"
  human="$(printf "Merge branch 'main' into $branch\n" | G -C "$origin" commit-tree "$tip3^{tree}" -p "$tip3")"
  G -C "$origin" update-ref "refs/heads/$branch" "$human"
  printf 'skeleton v4+++\n' > "$sk/q-system/.q-system/scripts/steady.txt"
  ( cd "$sk" && G commit -qam skel-v4 )
  PATH="$work/bin:$PATH" bash "$sk/kipi-update.sh" >"$work/out4" 2>&1 || true
  [ "$(G -C "$origin" rev-parse "$branch")" = "$human" ] || fail "the carry overwrote a human commit on the open PR"
  grep -q 'holds a commit the carry did not write' "$work/out4" || fail "the skipped carry is not reported: $(grep 'sync carry' "$work/out4")"
  # PR #1174 round 1 major: an unreachable remote killed the whole fleet run
  # (exit 128 under set -e) before the summary and the capability gate.
  G -C "$inst" remote set-url origin "$work/no-such-origin.git"
  printf 'skeleton v5++++\n' > "$sk/q-system/.q-system/scripts/steady.txt"
  ( cd "$sk" && G commit -qam skel-v5 )
  local rc5=0
  PATH="$work/bin:$PATH" bash "$sk/kipi-update.sh" >"$work/out5" 2>&1 || rc5=$?
  grep -q '=== Summary ===' "$work/out5" || fail "an unreachable remote ended the run before its summary (rc $rc5): $(tail -n 5 "$work/out5")"
  grep -q 'SYNC CARRY NOT OPENED.*testinst(remote-unreachable)' "$work/out5" || \
    fail "an unreachable remote is not named in the carry handoff: $(grep -i 'carry' "$work/out5")"
  # A public repo, and one whose visibility gh cannot give, get no push and no PR (ASK-7405).
  # The project is updated and counted as ever. ssh is `false`, so a push would fail by name.
  # A gate that passes: without one each run here ends in 1, and the exit code shows nothing.
  G -C "$inst" remote set-url origin git@github.com:o/r.git
  echo 'raise SystemExit(0)' > "$sk/q-system/.q-system/scripts/capability-gate.py"
  ( cd "$sk" && G add -A && G commit -qm skel-gate )
  local calls rc6=0 rc7=0
  calls="$(grep -c '^pr ' "$work/gh.log")"
  echo public > "$work/gh.vis"
  GIT_SSH_COMMAND=false PATH="$work/bin:$PATH" bash "$sk/kipi-update.sh" >"$work/out6" 2>&1 || rc6=$?
  grep -q 'sync carry: held, origin is a public repo; nothing pushed' "$work/out6" || \
    fail "a public repo was not held: $(grep -i 'carry' "$work/out6")"
  ! grep -q 'SYNC CARRY NOT OPENED' "$work/out6" || fail "a held public repo is named as a push to retry"
  rm "$work/gh.vis"
  GIT_SSH_COMMAND=false PATH="$work/bin:$PATH" bash "$sk/kipi-update.sh" >"$work/out7" 2>&1 || rc7=$?
  grep -q 'SYNC CARRY NOT OPENED.*testinst(visibility-unknown)' "$work/out7" || \
    fail "a repo of unknown visibility was not held: $(grep -i 'carry' "$work/out7")"
  [ "$rc6 $rc7" = "0 0" ] || fail "a held carry made the run fail: exit $rc6 and $rc7: $(tail -n 5 "$work/out6")"
  [ "$(grep 'Updated:' "$work/out6")" = "$(grep 'Updated:' "$work/out5")" ] || fail "a held carry changed the count"
  [ "$(grep -c '^pr ' "$work/gh.log")" = "$calls" ] || fail "a held carry still asked for a PR"
  echo "PASS: the sync is carried to origin as one kipi-sync/main branch plus one PR, main untouched, founder, system-state and session commits left out, a moved skeleton fast-forwards the same PR"
}

assert_the_sync_is_carried_to_origin_through_a_pr_not_main
assert_the_dry_run_names_every_ahead_file_and_only_those
assert_the_refuse_flag_abandons_before_any_commit_or_write
assert_without_the_flag_the_sync_lands_and_the_summary_still_says_so
assert_the_report_depends_on_the_shipped_blob_check
assert_an_ahead_engine_file_refuses_without_any_flag
assert_a_behind_engine_file_still_syncs
assert_an_instance_only_engine_file_refuses_instead_of_being_deleted
assert_a_shipped_then_removed_engine_file_still_propagates
assert_an_engine_file_from_a_merged_pull_request_syncs
assert_an_engine_file_from_an_unmerged_branch_is_refused
assert_an_engine_file_is_never_deleted_on_a_pull_requests_word
