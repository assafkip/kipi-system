#!/usr/bin/env bash
# One mutant per NEW decision point of the duplicate check (ASK-6627). Every mutant
# must turn test_dup_at_filing.py RED, and the sweep proves each mutation landed
# (apply-mutant.py exits 1 on a target that is absent or ambiguous), because a
# mutation that silently misses reads as SURVIVED and lies.
# The sweep rewrites TRACKED files, so the restore is a trap and the stash is a
# mktemp: a fixed /tmp path is shared between concurrent sweeps.
set -u
# No .pyc: a same-size mutant inside one mtime tick otherwise runs stale bytecode and reads SURVIVED.
export PYTHONDONTWRITEBYTECODE=1
D=q-system/.q-system/scripts/dup_at_filing.py
A=q-system/.q-system/scripts/alert-to-linear.py
L=q-system/.q-system/scripts/spillover-linear-check.py
T=q-system/.q-system/tests/test_dup_at_filing.py
O=$(mktemp -d "${TMPDIR:-/tmp}/dupmut.XXXXXX")
cp "$D" "$O/d"; cp "$A" "$O/a"; cp "$L" "$O/l"
restore () { cp "$O/d" "$D"; cp "$O/a" "$A"; cp "$O/l" "$L"; return 0; }
trap restore EXIT INT TERM

mutate () {
  local name="$1" file="$2"; shift 2
  restore
  if ! python3 q-system/.q-system/scripts/test/apply-mutant.py "$file" "$@"; then
    echo "BROKEN TARGET: $name"; return
  fi
  if python3 -m pytest -q -x "$T" >"$O/out" 2>&1; then
    echo "SURVIVED (BAD): $name"
  else
    echo "killed: $name"
  fi
}

mutate "threshold boundary: at-threshold no longer folds" "$D" \
  'if p >= threshold and' 'if p > threshold and'
mutate "threshold None no longer means off" "$D" \
  'if threshold is None:
        return None' 'if False:
        return None'
mutate "a Jev error on one pair aborts instead of skipping" "$D" \
  'filing as usual\n")
                continue' 'filing as usual\n")
                raise'
mutate "a whole-step failure raises instead of filing" "$D" \
  'except Exception as exc:                       # noqa: BLE001
        sys.stderr.write(f"dup-at-filing: check failed' 'except KeyError as exc:
        sys.stderr.write(f"dup-at-filing: check failed'
mutate "a ticket can be its own candidate" "$D" \
  'if c.get("identifier") and c.get("identifier") == new.get("identifier"):' 'if False:'
mutate "the pair cap is gone" "$D" 'for _, c, why in out[:max_pairs]]' 'for _, c, why in out]'
mutate "an empty Jev answer reads as no" "$D" 'if v is None:' 'if False:'
mutate "the time budget is ignored" "$D" 'if time.monotonic() - started > budget:' 'if False:'
mutate "the per-call Jev timeout is no longer the bounded one" "$D" 'with urllib.request.urlopen(req, timeout=CALL_TIMEOUT_SECONDS) as resp:
            return json.loads(resp.read())' 'with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())'
mutate "the source ticket counts as an id mention" "$D" 'ids_text = _FROM.sub("", text)' 'ids_text = text'
mutate "the pool ignores the project" "$D" 'if project_id is not _DEFAULT and' 'if False and'
mutate "a fold is recorded as an owned ticket" "$L" 'link.update(state="folded"' 'link.update(state="filed"'
mutate "the fold match is unanchored" "$L" 'r"\A\s*(?:alert-to-linear:' 'r"(?:alert-to-linear:'
mutate "a fold row is retried as unlinked" "$L" '("appended", "rode", "folded")' '("appended", "rode")'
mutate "the duplicate check is not counted in the lock wait once on" "$D" 'return 5 * 30 + BUDGET_SECONDS + CALL_TIMEOUT_SECONDS' 'return 0'
mutate "the duplicate check is charged to every alert while off" "$D" '    if THRESHOLD is None:
        return 0
    return 5' '    return 5'
mutate "the model pin is jev-latest" "$D" 'MODEL = "jev-1.13.0"' 'MODEL = "jev-latest"'
mutate "title overlap accepts any overlap" "$D" '>= TITLE_OVERLAP_MIN' '>= 0.0'
mutate "two different PRs count as shared" "$D" 'if a["prs"] & b["prs"]:' 'if a["prs"] and b["prs"]:'
mutate "closed tickets enter the candidate pool" "$D" '"completed","canceled"' '"completed"'
mutate "the check runs even when off" "$A" \
  'if dup.THRESHOLD is None:
            return None                      # off: nothing fetched, nothing sent to Jev' 'if False:
            return None'
mutate "the fold posts no comment" "$A" \
  'ln.graphql(COMMENT_CREATE, {"input": {
            "issueId": hit["id"],' 'ln.graphql("query{__typename}", {"input": {
            "issueId": hit["id"],'
mutate "an unexpected error in the fold path raises instead of filing" "$A" \
  'except Exception as exc:                 # noqa: BLE001
        sys.stderr.write(f"dup-at-filing: skipped' 'except KeyError as exc:
        sys.stderr.write(f"dup-at-filing: skipped'
mutate "a hit with no issue id is folded anyway" "$A" 'if not hit or not hit.get("id"):' 'if not hit:'
