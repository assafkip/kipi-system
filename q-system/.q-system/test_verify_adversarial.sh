#!/usr/bin/env bash
# Adversarial test for verify.sh: does it actually BLOCK, or only pass tests?
#
# Every case builds a FRESH throwaway repo, breaks something real, runs the real
# script, and asserts the EXIT CODE. No mocks, no stubs, no fixtures.
#
# The harness lives OUTSIDE the repos it builds. The first version lived inside
# one and its own `git clean -fd` deleted it mid-run, which produced two
# phantom failures that had nothing to do with verify.sh. A test harness that
# perturbs its own subject is measuring itself.
VERIFY_SRC="${1:-$(cd "$(dirname "$0")" && pwd)/verify.sh}"
# The selector ships beside verify.sh and --staged reads it from the graded tree,
# so every fixture repo carries it exactly as a real instance does (ASK-1795).
SELECT_SRC="$(dirname "$VERIFY_SRC")/verify_select.py"
pass=0; fail=0

newrepo() {
  local d; d="$(mktemp -d)"
  git -C "$d" init -q .
  git -C "$d" config user.email t@t; git -C "$d" config user.name t
  mkdir -p "$d/q-system/.q-system"
  cp "$VERIFY_SRC" "$d/q-system/.q-system/verify.sh"
  if [ -f "$SELECT_SRC" ]; then cp "$SELECT_SRC" "$d/q-system/.q-system/verify_select.py"; fi
  printf "print('ok')\n" > "$d/good.py"
  printf '{"a": 1}\n'    > "$d/good.json"
  printf 'echo hi\n'     > "$d/good.sh"
  git -C "$d" add -A; git -C "$d" commit -qm init
  printf '%s' "$d"
}

check() {
  if [ "$2" = "$3" ]; then printf '  PASS  %-38s exit=%s\n' "$1" "$3"; pass=$((pass+1))
  else printf '  FAIL  %-38s exit=%s want=%s\n' "$1" "$3" "$2"; fail=$((fail+1)); fi
}

run() { ( cd "$1" && bash q-system/.q-system/verify.sh "$2" >/dev/null 2>&1 ); }

# --- baseline: a clean repo must PASS, or every later result is meaningless ---
R=$(newrepo); run "$R" --full; check "clean repo, --full" 0 $?; rm -rf "$R"

# --- it blocks on real breakage, at the staged gate ---
for case in "py:def (:bad.py" "json:{bad:bad.json" "sh:if [ 1 ; then:bad.sh"; do
  kind="${case%%:*}"; rest="${case#*:}"; body="${rest%:*}"; file="${rest##*:}"
  R=$(newrepo); printf '%s\n' "$body" > "$R/$file"; git -C "$R" add "$file"
  run "$R" --staged; check "broken $kind, --staged BLOCKS" 1 $?; rm -rf "$R"
done

# --- THE STAGED SNAPSHOT IS THE SUBJECT, not the working tree ---
# This is the entire reason --staged materialises the index into a temp dir.
R=$(newrepo)
printf 'def (\n' > "$R/good.py"           # TRACKED file, broken, NOT staged
printf 'x\n' > "$R/ok.txt"; git -C "$R" add ok.txt
run "$R" --staged; check "unstaged breakage ignored, --staged" 0 $?
run "$R" --full;   check "same breakage caught by --full" 1 $?
rm -rf "$R"

# --full deliberately does NOT see an untracked file. It runs at pre-push and in
# CI, and an untracked file reaches neither. Asserted so that if someone later
# widens --full to walk the filesystem, this goes red and they have to argue for
# it rather than drift into it.
R=$(newrepo)
printf 'def (\n' > "$R/never-tracked.py"
run "$R" --full;   check "untracked file NOT checked by --full" 0 $?
rm -rf "$R"

# --- a commit cannot smuggle breakage past --staged by leaving it unstaged ---
# The inverse of the case above: the file IS staged broken while the working
# tree copy is fine. A hook that checked the working tree would pass this.
R=$(newrepo)
printf 'def (\n' > "$R/sneak.py"; git -C "$R" add sneak.py
printf "print('fine')\n" > "$R/sneak.py"   # working tree now clean, index is not
run "$R" --staged; check "staged-broken/tree-clean BLOCKS" 1 $?
rm -rf "$R"

# --- THE ONE THAT MATTERS: nothing to check must FAIL, never pass ---
# A green exit meaning "I found no linter" is indistinguishable from "your code
# is fine" at any call site that reads only the exit code.
E="$(mktemp -d)"; git -C "$E" init -q .
git -C "$E" config user.email t@t; git -C "$E" config user.name t
mkdir -p "$E/q-system/.q-system"; cp "$VERIFY_SRC" "$E/q-system/.q-system/verify.sh"
# verify.sh IS TRACKED NOWHERE HERE, and that is the point of the fixture
# (ASK-1900). `git add -A` tracked the copy of verify.sh itself, which is a .sh,
# so SHFILES was non-empty and the shell-syntax check DID run -- this case had no
# empty repo to assert about. It still went red, because a repo with no tracked
# .json used to kill the script at the JSONFILES `grep -v` under pipefail: exit 1
# with no message. Green for a reason unrelated to its own claim, and it turned
# red the moment that silent death was fixed. Staging only readme.txt leaves
# genuinely zero checks to discover, so the case now measures what it says.
printf 'hello\n' > "$E/readme.txt"; git -C "$E" add readme.txt
git -C "$E" commit -qm init
run "$E" --full; check "empty repo FAILS (cannot-run)" 1 $?; rm -rf "$E"

# --- a manifest naming a vanished suite must FAIL, never silently skip ---
R=$(newrepo)
printf 'no-such-dir\n' > "$R/.verify-suites"
printf 'x\n' > "$R/t.txt"; git -C "$R" add .verify-suites t.txt
run "$R" --staged; check "missing suite dir FAILS" 1 $?; rm -rf "$R"

# --- nothing staged is a no-op. A hook that blocks an empty commit gets removed ---
R=$(newrepo); run "$R" --staged; check "nothing staged, --staged no-op" 0 $?; rm -rf "$R"

# --- bad argument is refused, not silently treated as --full ---
R=$(newrepo)
( cd "$R" && bash q-system/.q-system/verify.sh --oops >/dev/null 2>&1 )
check "unknown mode refused" 2 $?; rm -rf "$R"

# --- THE HOOK ENVIRONMENT. git exports GIT_DIR and GIT_INDEX_FILE to its hooks,
# and --staged builds a worktree, which inherits them and dies on the parent's
# relative index path. Measured 2026-08-27: --staged passed by hand and refused
# on every lefthook pre-commit call, which is the worst split there is, because
# the by-hand run is the one you use to convince yourself the gate works.
# Every other case here runs with a clean environment and CANNOT see it.
R=$(newrepo)
printf 'x = 1\n' > "$R/ok.py"; git -C "$R" add ok.py
( cd "$R" && GIT_DIR=.git GIT_INDEX_FILE=.git/index \
    bash q-system/.q-system/verify.sh --staged >/dev/null 2>&1 )
check "--staged works under hook env" 0 $?; rm -rf "$R"

# --- THE STAGED MANIFEST DECIDES, NOT THE WORKING TREE'S. Both reads used
# $REPO, which is identical in --full and wrong in --staged: the snapshot's
# checks were chosen by whatever .verify-suites happened to be lying in the
# working tree. Here the STAGED manifest names a directory that does not exist
# (which verify.sh must refuse) while the WORKING TREE manifest is valid. The
# old code read the working tree, found a fine manifest, and passed.
R=$(newrepo)
mkdir -p "$R/realsuite"
printf 'def test_ok():\n    assert True\n' > "$R/realsuite/test_ok.py"
printf 'realsuite\n' > "$R/.verify-suites"
git -C "$R" add .verify-suites realsuite/test_ok.py
git -C "$R" commit -qm "good manifest"
# stage a BAD manifest, then put the good one back in the working tree only
printf 'no-such-dir\n' > "$R/.verify-suites"
git -C "$R" add .verify-suites
printf 'realsuite\n' > "$R/.verify-suites"
run "$R" --staged; check "staged manifest decides, not the worktree" 1 $?

# --- A DELETION-ONLY COMMIT MUST STILL BE CHECKED. The scoping list excludes
# deletions on purpose (you cannot syntax-check a file that will not exist), and
# one variable used to answer both "what do I scope to" and "is this commit
# empty". So a commit that ONLY deletes files produced an empty list, hit the
# nothing-staged early exit, and passed at exit 0 having run nothing at all.
# Deleting the last caller of a module, or deleting a test, is exactly the
# change a floor should look at: the remaining tree still has to parse.
R=$(newrepo)
printf 'x = 1\n' > "$R/keep.py"
printf 'def gone():\n    pass\n' > "$R/doomed.py"
git -C "$R" add keep.py doomed.py
git -C "$R" commit -qm "add"
printf 'this is not python(\n' > "$R/keep.py"
git -C "$R" add keep.py
git -C "$R" commit -qm "break it"
git -C "$R" rm -q doomed.py
# keep.py is broken in the committed tree, and the staged set is a deletion
# ONLY. The old code skipped everything here and exited 0.
run "$R" --staged; check "deletion-only commit is still checked" 1 $?

# --- THE DEEPER HALF of the same leak. Sanitizing only `worktree add` stops the
# crash and leaves every CHECK running with the hook's git environment, so a
# test that shells out to git asks the PARENT repo from inside the snapshot.
# This case owns a suite whose test does exactly that; case 13 cannot see it,
# because a repo with no git-aware test passes either way.
R=$(newrepo)
mkdir -p "$R/suite"
printf 'suite\n' > "$R/.verify-suites"
cat > "$R/suite/test_tracked.py" <<'PYEOF'
import subprocess
def test_git_sees_the_tracked_file():
    # ls-files prints paths relative to CWD, and pytest runs from the suite dir,
    # so this is "test_tracked.py" and not "suite/test_tracked.py". Under the
    # env leak GIT_DIR=.git resolves against THIS dir, finds nothing, and git
    # exits with empty stdout, which is what makes the assertion discriminate.
    r = subprocess.run(["git", "ls-files"], capture_output=True, text=True)
    assert "test_tracked.py" in r.stdout, (r.returncode, r.stdout, r.stderr)
PYEOF
git -C "$R" add .verify-suites suite/test_tracked.py
( cd "$R" && GIT_DIR=.git GIT_INDEX_FILE=.git/index \
    bash q-system/.q-system/verify.sh --staged >/dev/null 2>&1 )
check "git-aware test correct under hook env" 0 $?; rm -rf "$R"

# --- A FAILING TEST INSIDE A STAGED MANIFEST SUITE MUST BLOCK. ---
#
# THE HOLE THIS FILLS (2026-08-29). Fifteen cases existed and not one of them
# ran a suite that FAILS. Every manifest case asserted a STRUCTURAL refusal --
# missing directory, wrong manifest, deletion-only -- so the line that actually
# invokes pytest was never graded on a red suite. Measured by mutation: replace
# the --staged pytest invocation with `true` and all 16 cases still passed. A
# floor whose whole job is running your tests had no test proving it runs them.
#
# It matters more now that --staged and --full invoke pytest DIFFERENTLY
# (--ff -x -o cache_dir on the staged path only). That split doubled the number
# of call sites a mutation can hide in, and the two cases below grade both.
R=$(newrepo)
mkdir -p "$R/suite"
printf 'suite\n' > "$R/.verify-suites"
printf 'def test_red():\n    assert False\n' > "$R/suite/test_red.py"
git -C "$R" add .verify-suites suite/test_red.py
run "$R" --staged; check "failing test in staged suite BLOCKS" 1 $?
# The same red suite through the OTHER invocation. --full keeps neither --ff nor
# -x, so it is a genuinely separate code path and a mutation of one does not
# show up in the other.
git -C "$R" commit -qm "commit the red suite"
run "$R" --full; check "failing test in suite BLOCKS --full" 1 $?; rm -rf "$R"

# --- AND THE GREEN CASE, so the two above cannot pass by always-refusing. ---
# Without this a verify.sh that returned 1 unconditionally would score 18/18.
R=$(newrepo)
mkdir -p "$R/suite"
printf 'suite\n' > "$R/.verify-suites"
printf 'def test_green():\n    assert True\n' > "$R/suite/test_green.py"
git -C "$R" add .verify-suites suite/test_green.py
run "$R" --staged; check "passing test in staged suite PASSES" 0 $?; rm -rf "$R"

# --- THE FLOOR MAY NOT LEAVE ANYTHING BEHIND IN THE TREE IT IS GRADING. ---
#
# Codex major, PR #269, PARTIALLY confirmed. The staged path passes pytest
# `-o cache_dir`, and that path used to be `$REPO/.verify-cache`: a directory
# created inside the working tree of the repo being graded.
#
# What was NOT reproducible is the harm Codex named. Measured 2026-08-29 on a
# throwaway repo: after a staged run against the old path, `.verify-cache/`
# exists on disk and `git status --porcelain` is EMPTY, because pytest writes a
# `.gitignore` containing `*` into its own cache dir. So `git add -A` picks up
# nothing and no cache file can ride into a commit. A porcelain assertion here
# would have been decoration: it passes against the defect.
#
# The real cost is smaller and still real: a stray directory in the source tree,
# and one cache per worktree instead of one shared cache. The cure is the same
# either way, and it is the stronger one -- git's COMMON dir, which git never
# walks for status and which every worktree of the repo shares.
#
# So this case measures the FILESYSTEM, not git: no path may appear under the
# repo root that was not there before. That is what actually changes, so it is
# what can actually fail.
R=$(newrepo)
mkdir -p "$R/suite"
printf 'suite\n' > "$R/.verify-suites"
printf 'def test_green():\n    assert True\n' > "$R/suite/test_green.py"
git -C "$R" add .verify-suites suite/test_green.py
BEFORE=$(find "$R" -mindepth 1 -maxdepth 1 -not -name .git | sort)
run "$R" --staged >/dev/null 2>&1
AFTER=$(find "$R" -mindepth 1 -maxdepth 1 -not -name .git | sort)
if [ "$BEFORE" = "$AFTER" ]; then
  check "staged run leaves nothing behind in the tree" 0 0
else
  echo "  tree gained paths:"
  comm -13 <(printf '%s\n' "$BEFORE") <(printf '%s\n' "$AFTER") | sed 's/^/    /'
  check "staged run leaves nothing behind in the tree" 0 1
fi
rm -rf "$R"

# --- THE COMPILER'S CHECKS, NOT ONLY THE PARSER'S ---
#
# Codex major, PR #277. The python-syntax check moved from py_compile to
# ast.parse to stop a full disk being reported as a syntax error. Removing the
# write was right; removing the COMPILER with it was the accident. ast.parse
# only parses, and six real SyntaxError classes are raised by the compiler
# rather than the parser -- every one of them previously caught, and every one
# waved through afterwards.
#
# The fifteen existing cases could not see it: the only python case was
# `def (`, a genuine PARSE error, which ast.parse catches too. A check whose
# single fixture passes under both implementations cannot tell them apart.
#
# One case per class, so this can fail for each reason separately.
for case in "return 1:return-outside-function" \
            "break:break-outside-loop" \
            "continue:continue-outside-loop" \
            "yield 1:yield-outside-function"; do
  body="${case%%:*}"; label="${case##*:}"
  R=$(newrepo); printf '%s\n' "$body" > "$R/bad.py"; git -C "$R" add bad.py
  run "$R" --staged; check "compiler-only: $label BLOCKS" 1 $?
  rm -rf "$R"
done

# The two that need more than one line.
R=$(newrepo)
printf 'def f(a, a):\n    pass\n' > "$R/bad.py"; git -C "$R" add bad.py
run "$R" --staged; check "compiler-only: duplicate parameter BLOCKS" 1 $?
rm -rf "$R"

R=$(newrepo)
printf 'def f():\n    await g()\n' > "$R/bad.py"; git -C "$R" add bad.py
run "$R" --staged; check "compiler-only: await outside async BLOCKS" 1 $?
rm -rf "$R"

# --- AND A VALID FILE WITH A UTF-8 BOM MUST STILL PASS ---
#
# Codex minor, same PR. Reading source as plain utf-8 leaves the BOM in the
# string and the compiler then reports a SyntaxError on a file the interpreter
# itself runs happily. tokenize.open strips it and honours the PEP 263 coding
# cookie, which is what the interpreter does on load.
#
# No such file is in the repo today. That is exactly why it needs a case: a
# false FAIL on a valid file is how a floor gets switched off, and this one
# would have waited for the first contributor on an editor that writes BOMs.
R=$(newrepo)
printf '\xef\xbb\xbfdef f():\n    return 1\n' > "$R/withbom.py"
git -C "$R" add withbom.py
run "$R" --staged; check "valid file with a UTF-8 BOM still PASSES" 0 $?
rm -rf "$R"

# --- ASK-1795: --staged RUNS THE TESTS THAT OWN THE CHANGE, NOT THE WHOLE SUITE ---
#
# Every commit touching q-consult/ in consulting ran ~6300 tests (620s, 788s
# measured 2026-09-18). Each fixture below holds a suite with one RED test that
# names nothing, test_red_bystander.py. It is the witness: a staged run that
# passes proves it was NOT run, and a run that must reach the full suite proves
# it WAS, because it blocks. Committed with plain `git commit`, the fixture repo
# has no hook, so the red test can sit in history.
ownrepo() {
  local d; d="$(newrepo)"
  mkdir -p "$d/suite"
  printf 'suite\n' > "$d/.verify-suites"
  printf 'VALUE = 1\n' > "$d/suite/mod_a.py"
  printf 'import mod_a\ndef test_a():\n    assert mod_a.VALUE == 1\n' > "$d/suite/test_mod_a.py"
  printf 'def test_bystander():\n    assert False\n' > "$d/suite/test_red_bystander.py"
  printf '{"k": 1}\n' > "$d/suite/data.json"
  printf 'import json\ndef test_data():\n    assert json.load(open("data.json"))["k"] == 1\n' \
    > "$d/suite/test_data.py"
  git -C "$d" add -A; git -C "$d" commit -qm fixture
  printf '%s' "$d"
}

R=$(ownrepo)
printf 'VALUE = 1\n# touched\n' > "$R/suite/mod_a.py"; git -C "$R" add suite/mod_a.py
OUT="$( cd "$R" && bash q-system/.q-system/verify.sh --staged 2>&1 )"; rc=$?
check "staged module runs ONLY its owning test" 0 $rc
case "$OUT" in
  *"(1 selected)"*) check "selection is printed with its count" 0 0 ;;
  *) echo "$OUT" | sed 's/^/    /'; check "selection is printed with its count" 0 1 ;;
esac
case "$OUT" in
  *"named as 'mod_a' by 1 test file"*) check "selection prints its reason" 0 0 ;;
  *) check "selection prints its reason" 0 1 ;;
esac
rm -rf "$R"

# THE NEGATIVE SELF-TEST. Narrowing must not mean skipping: a red OWNING test
# still blocks.
R=$(ownrepo)
printf 'VALUE = 2\n' > "$R/suite/mod_a.py"; git -C "$R" add suite/mod_a.py
run "$R" --staged; check "red owning test still BLOCKS" 1 $?; rm -rf "$R"

# A staged test file selects itself.
R=$(ownrepo)
printf 'def test_new():\n    assert False\n' > "$R/suite/test_new.py"; git -C "$R" add suite/test_new.py
run "$R" --staged; check "staged red test file BLOCKS" 1 $?; rm -rf "$R"

# A data file selects the tests that name its basename.
R=$(ownrepo)
printf '{"k": 2}\n' > "$R/suite/data.json"; git -C "$R" add suite/data.json
run "$R" --staged; check "staged json runs the test naming it" 1 $?; rm -rf "$R"

# A path NO test names, and no declared fallback: the FULL suite runs, so the
# bystander blocks. Never an empty selection that passes.
R=$(ownrepo)
printf 'notes\n' > "$R/suite/readme.md"; git -C "$R" add suite/readme.md
run "$R" --staged; check "unowned path, no fallback -> full suite" 1 $?; rm -rf "$R"

# The same path with a DECLARED fallback runs the fallback, and the fallback is
# really run: green passes, red blocks.
R=$(ownrepo)
printf 'test_mod_a.py\n' > "$R/suite/.verify-fallback"
printf 'notes\n' > "$R/suite/readme.md"; git -C "$R" add suite/readme.md suite/.verify-fallback
run "$R" --staged; check "unowned path runs the declared fallback" 0 $?; rm -rf "$R"
R=$(ownrepo)
printf 'test_red_bystander.py\n' > "$R/suite/.verify-fallback"
printf 'notes\n' > "$R/suite/readme.md"; git -C "$R" add suite/readme.md suite/.verify-fallback
run "$R" --staged; check "a red declared fallback BLOCKS" 1 $?; rm -rf "$R"

# conftest collect_ignore still holds. Explicit pytest file arguments bypass it
# (measured, pytest 9.0.3), which is why selection prunes at collection instead.
R=$(ownrepo)
printf 'collect_ignore = ["test_ignored.py"]\n' > "$R/suite/conftest.py"
printf 'import mod_a\ndef test_ign():\n    assert False\n' > "$R/suite/test_ignored.py"
git -C "$R" add -A; git -C "$R" commit -qm ignore
printf 'VALUE = 1\n# touched\n' > "$R/suite/mod_a.py"; git -C "$R" add suite/mod_a.py
run "$R" --staged; check "collect_ignore still honoured" 0 $?; rm -rf "$R"

# A staged pytest config changes every test: full suite.
R=$(ownrepo)
printf '# touched\n' > "$R/suite/conftest.py"; git -C "$R" add suite/conftest.py
run "$R" --staged; check "staged conftest -> full suite" 1 $?; rm -rf "$R"

# No selector in the graded tree: the full suite, never a skip. The fixture's
# verify.sh sits in the same dir, so SCRIPT_DIR finds nothing either.
R=$(ownrepo)
git -C "$R" rm -q q-system/.q-system/verify_select.py
printf 'VALUE = 1\n# touched\n' > "$R/suite/mod_a.py"; git -C "$R" add suite/mod_a.py
run "$R" --staged; check "missing selector -> full suite" 1 $?; rm -rf "$R"

# --full is untouched: the bystander blocks.
R=$(ownrepo); run "$R" --full; check "--full still runs every test" 1 $?; rm -rf "$R"

# --- A RENAME HIDES THE OLD MODULE NAME unless renames are off (PR #371 review).
# `git diff --cached --name-only` detects renames and prints only the NEW path,
# so a `git mv mod_a.py mod_b.py` left the tests that still import mod_a
# unselected: they took the declared fallback and the commit passed with a
# broken import. Visible only once a suite declares a fallback, which is the
# consulting case this was built for.
R=$(ownrepo)
printf 'test_data.py\n' > "$R/suite/.verify-fallback"
git -C "$R" add suite/.verify-fallback; git -C "$R" commit -qm fallback
git -C "$R" mv suite/mod_a.py suite/mod_b.py
run "$R" --staged; check "a renamed module still selects its tests" 1 $?; rm -rf "$R"

# --- AN __init__.py IS ITS PACKAGE, not the literal string "__init__".
# At the suite root dirname is empty, so the name fell back to "__init__" and
# selected whichever file happened to contain that token. Here the red test
# names the package and nothing names "__init__", so the old behaviour took the
# green fallback and passed.
R=$(ownrepo)
printf 'test_data.py\n' > "$R/suite/.verify-fallback"
printf '' > "$R/suite/__init__.py"
printf 'def test_pkg():\n    """guards the suite package"""\n    assert False\n' \
  > "$R/suite/test_pkg_named.py"
git -C "$R" add -A; git -C "$R" commit -qm pkg
printf '# touched\n' > "$R/suite/__init__.py"; git -C "$R" add suite/__init__.py
run "$R" --staged; check "__init__.py selects by package name" 1 $?; rm -rf "$R"

# --- THE COMMIT DOOR SELECTS BY IMPORT, NOT BY BARE WORD (2026-10-05) ---
# A module called `send` selected 95 test files in one instance that merely SAY "send";
# 11 import it. Each red witness below reaches mod_a one way; --staged must run it.
R=$(ownrepo)
printf 'def test_word():\n    """mod_a is mentioned here and never imported"""\n    assert False\n' \
  > "$R/suite/test_mentions_word.py"
git -C "$R" add -A; git -C "$R" commit -qm word
printf 'VALUE = 1\n# touched\n' > "$R/suite/mod_a.py"; git -C "$R" add suite/mod_a.py
run "$R" --staged; check "staged: a bare-word mention is NOT an owner" 0 $?
# Control: the push door's broad rule still picks the same file.
SEL="$(printf 'suite/mod_a.py\n' | python3 "$R/q-system/.q-system/verify_select.py" \
        --target "$R" --suite suite --door changed 2>/dev/null)"
case "$SEL" in *test_mentions_word.py*) check "changed door keeps the broad rule" 0 0 ;;
  *) check "changed door keeps the broad rule" 0 1 ;; esac
rm -rf "$R"

for witness in \
  'lazy:def test_w():\n    import mod_a\n    assert mod_a.VALUE == 2\n' \
  'named:def test_w():\n    assert False\n' \
  'path:import pathlib\ndef test_w():\n    assert not pathlib.Path("mod_a.py").exists()\n' \
  'unparseable:def test_w(:\n'; do
  kind="${witness%%:*}"; body="${witness#*:}"
  R=$(ownrepo)
  f="test_witness_$kind.py"; [ "$kind" = named ] && f="test_mod_a_extra.py"
  printf "$body" > "$R/suite/$f"
  git -C "$R" add -A; git -C "$R" commit -qm witness
  printf 'VALUE = 1\n# touched\n' > "$R/suite/mod_a.py"; git -C "$R" add suite/mod_a.py
  run "$R" --staged; check "staged: $kind owner is selected and BLOCKS" 1 $?
  rm -rf "$R"
done

# --- PARALLEL AT THE COMMIT DOOR, AND .verify-serial REALLY SERIAL ---
# Witnesses read PYTEST_XDIST_WORKER, which xdist sets in every worker and is
# absent in a single-process run. Without xdist the run must SAY it is serial.
R=$(ownrepo)
printf 'import os, mod_a\ndef test_par():\n    assert os.environ.get("PYTEST_XDIST_WORKER")\n' \
  > "$R/suite/test_mod_a_par.py"
git -C "$R" add -A; git -C "$R" commit -qm par
printf 'VALUE = 1\n# touched\n' > "$R/suite/mod_a.py"; git -C "$R" add suite/mod_a.py
if python3 -c "import xdist" 2>/dev/null; then
  run "$R" --staged; check "staged runs under xdist workers" 0 $?
  ( cd "$R" && KIPI_VERIFY_NO_XDIST=1 bash q-system/.q-system/verify.sh --staged >/dev/null 2>&1 )
  check "control: without xdist the witness FAILS" 1 $?
  printf 'test_mod_a_ser.py\n' > "$R/suite/.verify-serial"
  printf 'import os, mod_a\ndef test_ser():\n    assert not os.environ.get("PYTEST_XDIST_WORKER")\n' \
    > "$R/suite/test_mod_a_ser.py"
  # Committed, so only mod_a.py is staged: a staged .verify-serial is a path no
  # test names and would take the full-suite fallback, hiding what is measured.
  git -C "$R" add suite/.verify-serial suite/test_mod_a_ser.py; git -C "$R" commit -qm ser
  run "$R" --staged; check ".verify-serial file runs in one process" 0 $?
  printf 'import mod_a\ndef test_ser():\n    assert False\n' > "$R/suite/test_mod_a_ser.py"
  git -C "$R" commit -qam red-ser
  printf 'VALUE = 1\n# touched again\n' > "$R/suite/mod_a.py"; git -C "$R" add suite/mod_a.py
  run "$R" --staged; check "a red .verify-serial file BLOCKS" 1 $?
else
  # Pinned: verify now picks another interpreter when one has xdist (ASK-6630),
  # and this case is about the one probed above.
  OUT="$( cd "$R" && KIPI_VERIFY_PYTHON="$(command -v python3)" bash q-system/.q-system/verify.sh --staged 2>&1 )"
  case "$OUT" in *"pytest-xdist not installed -> serial"*) check "no xdist: says serial" 0 0 ;;
    *) check "no xdist: says serial" 0 1 ;; esac
fi
rm -rf "$R"

# --- PR #521 REVIEW: a suite that is itself a PACKAGE is imported package-
# qualified (`from suite import mod_a`, as voiceloop's tests do). Matched against
# the suite-relative path that owner was skipped, and this red test passed.
R=$(ownrepo)
printf 'def test_q():\n    from suite import mod_a\n    assert False\n' > "$R/suite/test_qualified.py"
git -C "$R" add -A; git -C "$R" commit -qm qualified
printf 'VALUE = 1\n# touched\n' > "$R/suite/mod_a.py"; git -C "$R" add suite/mod_a.py
run "$R" --staged; check "staged: package-qualified owner BLOCKS" 1 $?
rm -rf "$R"

# --- PR #521 REVIEW: a .verify-serial entry naming no file must not leave the
# suite under xdist. The witness needs a worker, so it FAILS once the run drops
# to one process, and the reason is printed.
if python3 -c "import xdist" 2>/dev/null; then
  R=$(ownrepo)
  printf 'import os, mod_a\ndef test_par():\n    assert os.environ.get("PYTEST_XDIST_WORKER")\n' \
    > "$R/suite/test_mod_a_par.py"
  printf 'test_typo_does_not_exist.py\n' > "$R/suite/.verify-serial"
  git -C "$R" add -A; git -C "$R" commit -qm typo
  printf 'VALUE = 1\n# touched\n' > "$R/suite/mod_a.py"; git -C "$R" add suite/mod_a.py
  OUT="$( cd "$R" && bash q-system/.q-system/verify.sh --staged 2>&1 )"; rc=$?
  check "typo in .verify-serial -> single-process" 1 $rc
  case "$OUT" in *"names a missing file: test_typo_does_not_exist.py"*)
    check "typo in .verify-serial is named" 0 0 ;;
    *) check "typo in .verify-serial is named" 0 1 ;; esac
  rm -rf "$R"
fi

# --- ASK-6630: THE PYTEST INTERPRETER IS PICKED, NOT INHERITED ---
# 2026-12-07: a shell hook put a venv with pytest and no xdist first on PATH, and
# a commit ran 700 files serially for 1890s. The stand-in is the real python with
# xdist hidden by a sitecustomize, first on PATH. The xdist witness must pass
# because verify picks the candidate that has xdist; with no such candidate, and
# for a venv inside the repo, it must keep the PATH python and say serial.
_real_py="$(command -v python3)"
if "$_real_py" -c "import xdist" 2>/dev/null; then
  # Not a sitecustomize: Homebrew python adds its site-packages through its own
  # sitecustomize, and shadowing it hid pytest too. A fake xdist package first on
  # PYTHONPATH fails the import; plugin autoload is off so pytest does not load
  # the real xdist's entry point anyway.
  _mk_noxdist_py() {  # $1 = dir that gets bin/python3
    mkdir -p "$1/bin" "$1/block/xdist"
    printf 'raise ImportError("xdist hidden by the ASK-6630 stand-in")\n' > "$1/block/xdist/__init__.py"
    printf '#!/bin/sh\nPYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH="%s${PYTHONPATH:+:$PYTHONPATH}" exec "%s" "$@"\n' \
      "$1/block" "$_real_py" > "$1/bin/python3"
    chmod +x "$1/bin/python3"
  }
  _par_repo() {
    local r; r=$(ownrepo)
    printf 'import os, mod_a\ndef test_par():\n    assert os.environ.get("PYTEST_XDIST_WORKER")\n' \
      > "$r/suite/test_mod_a_par.py"
    git -C "$r" add -A; git -C "$r" commit -qm par
    printf 'VALUE = 1\n# touched\n' > "$r/suite/mod_a.py"; git -C "$r" add suite/mod_a.py
    printf '%s\n' "$r"
  }
  _NX="$(mktemp -d)"; _mk_noxdist_py "$_NX"
  "$_NX/bin/python3" -c "import xdist" 2>/dev/null
  check "control: the stand-in python has no xdist" 1 $?
  "$_NX/bin/python3" -c "import pytest" 2>/dev/null
  check "control: the stand-in python has pytest" 0 $?

  R=$(_par_repo)
  OUT="$( cd "$R" && PATH="$_NX/bin:$PATH" KIPI_VERIFY_PYTHON_CANDIDATES="$_real_py" \
          bash q-system/.q-system/verify.sh --staged 2>&1 )"; rc=$?
  check "PATH python without xdist: verify picks the one with xdist" 0 $rc
  case "$OUT" in *"pytest interpreter: $_real_py"*) check "picked interpreter is named" 0 0 ;;
    *) check "picked interpreter is named" 0 1 ;; esac
  rm -rf "$R"

  R=$(_par_repo)
  OUT="$( cd "$R" && PATH="$_NX/bin:$PATH" KIPI_VERIFY_PYTHON_CANDIDATES="" \
          bash q-system/.q-system/verify.sh --staged 2>&1 )"; rc=$?
  check "no candidate with xdist: serial fallback (witness FAILS)" 1 $rc
  case "$OUT" in *"pytest-xdist not installed -> serial"*) check "fallback says serial" 0 0 ;;
    *) check "fallback says serial" 0 1 ;; esac
  rm -rf "$R"

  R=$(_par_repo)
  _mk_noxdist_py "$R/.venv"; printf '.venv/\n' >> "$R/.git/info/exclude"
  ( cd "$R" && PATH="$R/.venv/bin:$PATH" VIRTUAL_ENV="$R/.venv" \
      KIPI_VERIFY_PYTHON_CANDIDATES="$_real_py" bash q-system/.q-system/verify.sh --staged >/dev/null 2>&1 )
  check "a venv inside the repo is kept (witness FAILS serially)" 1 $?
  # PR #1155 minor: the repo venv is active but ANOTHER python is first on PATH.
  ( cd "$R" && PATH="$_NX/bin:$R/.venv/bin:$PATH" VIRTUAL_ENV="$R/.venv" \
      KIPI_VERIFY_PYTHON_CANDIDATES="$_real_py" bash q-system/.q-system/verify.sh --staged >/dev/null 2>&1 )
  check "repo venv active, other python first: pick moves to xdist" 0 $?
  rm -rf "$R"

  R=$(_par_repo)
  ( cd "$R" && KIPI_VERIFY_PYTHON="$_NX/bin/python3" bash q-system/.q-system/verify.sh --staged >/dev/null 2>&1 )
  check "KIPI_VERIFY_PYTHON wins over the pick (witness FAILS serially)" 1 $?
  rm -rf "$R" "$_NX"
fi

echo
echo "adversarial: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
