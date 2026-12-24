#!/usr/bin/env python3
"""Paired test for client-name-guard.py (ASK-747).

WHY THIS FILE EXISTS. The guard shipped with no test, and its own introducing
commit was the defect: that message DOCUMENTED the bypass token, `if SKIP in
text` read the mention as an invocation, both stages printed `bypassed`, and the
guard never scanned the commit that introduced it.

DRIVEN THROUGH REAL `git commit`, NOT THROUGH A HAND-BUILT ARGV.

That is the whole point of this rewrite. The first attempt (PR #194) had a case
that passed only because it set LEFTHOOK_COMMIT_MSG_FILE -- a variable NOTHING in
this repo sets -- so a green suite hid a production path that could not work. So
every case here installs a real `.git/hooks/commit-msg` that calls the guard with
"$1" exactly as lefthook's `--message {1}` does, then runs a real `git commit`.
The producer of the message file is git itself. If the production path is broken,
these cases go red.

Each case also uses a real HOME with a real token list, because TOKENS_FILE is
resolved from Path.home() at import time.

NEGATIVE SELF-TEST:
    test-client-name-guard.py --against <path-to-other-guard>
points the same cases at another implementation. Against the pre-fix guard the
cases marked REGRESSION must FAIL. A case that passes against both versions is
not measuring this fix.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
GUARD = HERE.parent / "client-name-guard.py"

# Synthetic. NOT a real client name: this repo is public, which is the premise of
# the guard under test, and validate-separation Gate 1.2 refuses a shipped file
# that names a live instance.
CLIENT = "Zorptech"
# Synthetic stand-in for a token the private config records as NOT private.
OWN_PUBLIC = "Quillbox"
SKIP_TOKEN = "client-name-guard-skip"

results = []


def record(name, ok, detail=""):
    results.append((name, ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" -- {detail}" if detail else ""))


def make_repo(tmp, guard, armed=True):
    """A real git repo whose commit-msg hook calls the guard the way lefthook does.

    THE HOOK IS THE PRODUCTION WIRING, not a stand-in. lefthook.yml runs
    `client-name-guard.py --message {1}` in commit-msg; git passes the message
    file as $1. Nothing here invents a slot.
    """
    home = Path(tmp) / "home"
    (home / ".config" / "kipi").mkdir(parents=True)
    if armed:
        (home / ".config" / "kipi" / "client-tokens").write_text(
            f"# one token per line\n{CLIENT}\n")
    repo = Path(tmp) / "repo"
    repo.mkdir()
    for cmd in (["init", "-q"], ["config", "user.email", "t@t"],
                ["config", "user.name", "t"], ["config", "commit.gpgsign", "false"]):
        subprocess.run(["git"] + cmd, cwd=repo, check=True, capture_output=True)
    hook = repo / ".git" / "hooks" / "commit-msg"
    hook.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{guard}" --message "$1"\n')
    hook.chmod(0o755)
    return home, repo


def commit(repo, home, message, files=None):
    """Run a REAL `git commit -m`. Returns (rc, output). No --no-verify, ever."""
    for name, body in (files or {}).items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(body)
        subprocess.run(["git", "add", name], cwd=repo, check=True, capture_output=True)
    env = dict(os.environ, HOME=str(home))
    env.pop("LEFTHOOK_COMMIT_MSG_FILE", None)   # nothing may depend on this
    p = subprocess.run(["git", "commit", "-m", message], cwd=repo,
                       capture_output=True, text=True, env=env)
    return p.returncode, p.stdout + p.stderr


def head_count(repo):
    p = subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=repo,
                       capture_output=True, text=True)
    return int(p.stdout.strip()) if p.returncode == 0 else 0


def main(guard):
    print(f"client-name-guard self-test against: {guard}\n")

    # --- 1. REGRESSION: staged content is STILL scanned after the stage move ---
    # The check most likely to be silently lost by consolidating stages. A clean
    # message must not launder a client name sitting in the staged file.
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = make_repo(tmp, guard)
        rc, out = commit(repo, home, "ordinary commit message",
                         {"notes.md": f"internal note about {CLIENT}\n"})
        record("staged content still BLOCKS when the message is clean",
               rc != 0 and CLIENT.lower() in out.lower() and head_count(repo) == 0,
               f"rc={rc}")

    # --- 2. REGRESSION: a message that MENTIONS the token is still SCANNED -----
    # The originally reported hole, and the guard's own origin story.
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = make_repo(tmp, guard)
        rc, out = commit(
            repo, home,
            f"Add the guard\n\nAuthors bypass with the {SKIP_TOKEN} token when a\n"
            f"case study has recorded permission. Rolled out for {CLIENT}.\n",
            {"a.md": "clean\n"})
        record("prose mentioning the token is still SCANNED and BLOCKS",
               rc != 0 and head_count(repo) == 0, f"rc={rc}")

    # --- 3. `git commit -m` HAS a working bypass path -------------------------
    # The major that killed PR #194: its bypass did not exist for -m at all, so
    # the only way through was --no-verify. No --no-verify anywhere in this file.
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = make_repo(tmp, guard)
        rc, out = commit(
            repo, home,
            f"Publish the case study\n\nPermission recorded.\n\n"
            f"{SKIP_TOKEN}: case study, permission on file\n",
            {"study.md": f"# Case study\n\n{CLIENT} shipped it.\n"})
        record("a trailer bypasses on a real `git commit -m`",
               rc == 0 and head_count(repo) == 1, f"rc={rc}")

    # --- 4. REGRESSION: THE CROSS-COMMIT LEAK IS CLOSED -----------------------
    # The blocker that killed PR #194. Commit N bypasses legitimately; commit N+1
    # stages a client name with a CLEAN message and no bypass of its own. Under
    # #194 the bypass persisted in $GIT_DIR/COMMIT_EDITMSG and authorised N+1.
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = make_repo(tmp, guard)
        rc1, _ = commit(repo, home,
                        f"Publish case study\n\n{SKIP_TOKEN}: permission on file\n",
                        {"study.md": f"{CLIENT} shipped it.\n"})
        rc2, out2 = commit(repo, home, "unrelated follow-up, no bypass here",
                           {"leak.md": f"internal note about {CLIENT}\n"})
        record("a bypass in commit N does NOT authorise commit N+1",
               rc1 == 0 and rc2 != 0 and head_count(repo) == 1,
               f"N rc={rc1}, N+1 rc={rc2}")

    # --- 5. REGRESSION: the guard scans ITS OWN file --------------------------
    # "The guard cannot see itself": its source contains the skip token, and the
    # old pre-commit stage tested that token against its own staged diff.
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = make_repo(tmp, guard)
        planted = Path(guard).read_text() + f'\n# engagement notes for {CLIENT}\n'
        rc, out = commit(repo, home, "edit the guard",
                         {"client-name-guard.py": planted})
        record("a client name planted in client-name-guard.py itself BLOCKS",
               rc != 0 and head_count(repo) == 0, f"rc={rc}")

    # --- 6. a client name in the MESSAGE alone still blocks -------------------
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = make_repo(tmp, guard)
        rc, _ = commit(repo, home, f"work done for {CLIENT} today",
                       {"a.md": "clean content\n"})
        record("a client name in the message alone BLOCKS", rc != 0, f"rc={rc}")

    # --- 7. an INDENTED trailer is not an invocation --------------------------
    # Quoting the guard's own usage docstring inside a message must not bypass.
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = make_repo(tmp, guard)
        rc, _ = commit(repo, home,
                       f"Document the bypass\n\nThe usage block reads:\n\n"
                       f"    {SKIP_TOKEN}: some reason\n\nMentioned for {CLIENT}.\n",
                       {"a.md": "clean\n"})
        record("an INDENTED quote of the trailer does not bypass", rc != 0,
               f"rc={rc}")

    # --- 8. the ordinary path still works -------------------------------------
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = make_repo(tmp, guard)
        rc, _ = commit(repo, home, "an ordinary clean commit", {"a.md": "clean\n"})
        record("a clean commit passes", rc == 0 and head_count(repo) == 1,
               f"rc={rc}")

    # --- 9. no token list => WARN and pass, never block ------------------------
    # A fresh clone by someone who is not the founder has no clients to protect.
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = make_repo(tmp, guard, armed=False)
        rc, out = commit(repo, home, "ordinary", {"a.md": f"{CLIENT}\n"})
        record("no token list => WARN and pass, never block",
               rc == 0 and "no token list" in out, f"rc={rc}")

    # --- 10. REGRESSION: a recorded exclusion is honoured, exactly (ASK-2058) --
    # The scrub of this repo was refused because client-tokens still held the
    # founder's own public repo name, which private-terms.json already excludes
    # with a recorded reason. The pre-fix guard never read the exclusion.
    def armed_with_exclusion(tmp, config_text):
        home, repo = make_repo(tmp, guard)
        kipi = home / ".config" / "kipi"
        (kipi / "client-tokens").write_text(f"{CLIENT}\n{OWN_PUBLIC}\n")
        (kipi / "private-terms.json").write_text(config_text)
        return home, repo

    excl_cfg = '{"exclude": ["%s"], "json_sources": []}' % OWN_PUBLIC.lower()
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = armed_with_exclusion(tmp, excl_cfg)
        rc, out = commit(repo, home, "ordinary",
                         {"a.md": f"see the {OWN_PUBLIC} repo\n"})
        record("an excluded spelling passes", rc == 0 and head_count(repo) == 1,
               f"rc={rc}")
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = armed_with_exclusion(tmp, excl_cfg)
        rc, out = commit(repo, home, "ordinary",
                         {"a.md": f"internal note about {CLIENT}\n"})
        record("an exclusion is not a mute switch: other tokens still BLOCK",
               rc != 0 and head_count(repo) == 0, f"rc={rc}")
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = armed_with_exclusion(tmp, "{not json")
        rc, out = commit(repo, home, "ordinary",
                         {"a.md": f"see the {OWN_PUBLIC} repo\n"})
        record("an unreadable config excludes nothing (stricter, never quieter)",
               rc != 0 and head_count(repo) == 0, f"rc={rc}")

    # --- 11. REGRESSION: deal slugs from the registry are tokens (ASK-7002) ----
    # 2026-12-12: a prospect's slug that is a person's name passed every list.
    # Synthetic rows only. DEAL is the person-name slug; VENDOR is a hunt-list row
    # with a contact NAME and no email or touch, which must NOT arm its slug.
    DEAL, VENDOR = "dara-velnik", "pluvex"

    def armed_with_registry(tmp, rows=None, raw=None, exclude=()):
        home, repo = make_repo(tmp, guard)
        kipi = home / ".config" / "kipi"
        reg = home / "registry" / "clients.json"
        reg.parent.mkdir()
        reg.write_text(raw if raw is not None else json.dumps({"clients": rows}))
        (kipi / "private-terms.json").write_text(json.dumps({
            "exclude": list(exclude),
            "json_sources": [{"path": "~/registry/clients.json", "records": "clients"},
                             {"path": "~/registry/clients.json", "records": "clients"}]}))
        return home, repo

    ROWS = [{"slug": DEAL, "stage": "prospect", "last_touch": None,
             "contacts": [{"name": "x", "email": "x@example.invalid"}]},
            {"slug": VENDOR, "stage": "unknown", "last_touch": None,
             "contacts": [{"name": "y", "email": ""}]}]
    for label, msg, files in (
            ("slug in content", "ordinary", {"a.md": f"see {DEAL}/notes.md\n"}),
            ("slug in the message", f"follow up {DEAL}", {"a.md": "x\n"}),
            ("prose spelling", "ordinary", {"a.md": "met Dara Velnik today\n"})):
        with tempfile.TemporaryDirectory() as tmp:
            home, repo = armed_with_registry(tmp, ROWS)
            rc, out = commit(repo, home, msg, files)
            record(f"REGRESSION: a deal slug BLOCKS ({label})",
                   rc != 0 and head_count(repo) == 0, f"rc={rc}")
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = armed_with_registry(tmp, ROWS)
        rc, out = commit(repo, home, "ordinary",
                         {"a.md": f"the {VENDOR} api and a daravelnik word\n"})
        record("no recorded contact => slug not a token; ordinary words pass",
               rc == 0 and head_count(repo) == 1, f"rc={rc}")
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = armed_with_registry(tmp, ROWS)
        rc, out = commit(repo, home, "ordinary", {"a.md": f"about {CLIENT}\n"})
        record("with a registry, an already-listed client still BLOCKS",
               rc != 0 and head_count(repo) == 0, f"rc={rc}")
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = armed_with_registry(tmp, ROWS, exclude=[DEAL])
        rc, out = commit(repo, home, "ordinary", {"a.md": f"see {DEAL}\n"})
        record("a slug recorded as excluded passes",
               rc == 0 and head_count(repo) == 1, f"rc={rc}")
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = armed_with_registry(tmp, raw="{broken")
        rc1, out1 = commit(repo, home, "ordinary", {"a.md": f"see {DEAL}\n"})
        rc2, out2 = commit(repo, home, "ordinary", {"b.md": f"about {CLIENT}\n"})
        record("an unreadable registry is no crash; listed tokens still BLOCK",
               rc1 == 0 and rc2 != 0 and "Traceback" not in out1 + out2, f"rc={rc1},{rc2}")

    # PR #1129 round 1: a one-word slug that is a dictionary word is ordinary text.
    WORD = "harbor"   # synthetic slug that is also an English word
    # A COPY OF THE GUARD WITH ITS OWN WORD LIST. GitHub's Linux has no system list, so
    # these cases were skipped there and ran on the Mac only: 57 against 61 (2026-12-24).
    words_dir = tempfile.TemporaryDirectory()
    word_list = Path(words_dir.name) / "words"
    word_list.write_text(f"{WORD}\nApple\n")
    old = 'WORDS_FILE = Path("/usr/share/dict/words")'
    source = Path(guard).read_text()
    assert source.count(old) == 1, "the guard's word list moved; this copy would test nothing"
    with_words = Path(words_dir.name) / "client-name-guard.py"
    with_words.write_text(source.replace(old, f"WORDS_FILE = Path({str(word_list)!r})"))
    tracked, guard = guard, with_words
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = armed_with_registry(
            tmp, ROWS + [{"slug": WORD, "last_touch": "2026-12-01", "contacts": []}])
        rc, out = commit(repo, home, "ordinary", {"a.md": f"the {WORD} config\n"})
        rc2, _ = commit(repo, home, "ordinary", {"b.md": f"see {DEAL}\n"})
        record("a one-word slug that is a dictionary word passes; a two-word slug still BLOCKS",
               rc == 0 and rc2 != 0 and head_count(repo) == 1, f"rc={rc},{rc2}")
    guard = tracked

    # --- 12. --redact masks terms and never prints one (ASK-7002) ------------
    with tempfile.TemporaryDirectory() as tmp:
        home, _ = armed_with_registry(tmp, ROWS)
        p = subprocess.run([sys.executable, str(guard), "--redact"],
                           input=f"{DEAL} and Dara Velnik and {CLIENT}; {VENDOR} stays\n",
                           capture_output=True, text=True,
                           env=dict(os.environ, HOME=str(home)))
        o = p.stdout.lower()
        record("--redact masks slug, prose spelling and listed client",
               p.returncode == 0 and DEAL not in o and "velnik" not in o
               and CLIENT.lower() not in o and o.count("[client]") == 3
               and VENDOR in o, f"rc={p.returncode} out={p.stdout.strip()!r}")
        record("--redact never prints a term on stderr",
               "velnik" not in p.stderr.lower() and CLIENT.lower() not in p.stderr.lower()
               and "3" in p.stderr, p.stderr.strip())

    # --- 13. ASK-7012: one separator class, excluded paths, the tracked scan ---
    # A two-word slug sat in a public test's function name in snake_case and
    # passed: the guard matched only the hyphen and space spellings.
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = armed_with_registry(tmp, ROWS)
        rc, _ = commit(repo, home, "ordinary",
                       {"t.py": "def test_dara_velnik_case():\n    pass\n"})
        record("REGRESSION: a deal slug in snake_case BLOCKS",
               rc != 0 and head_count(repo) == 0, f"rc={rc}")
    FONTS = "plugins/kipi-design/skills/ui-ux-pro-max/data/google-fonts.csv"
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = make_repo(tmp, guard)
        rc1, _ = commit(repo, home, "vendored list", {FONTS: f"{CLIENT},Sans Serif\n"})
        rc2, _ = commit(repo, home, "ordinary", {"other.csv": f"{CLIENT},Sans Serif\n"})
        record("REGRESSION: the vendored font list is not read; the same line elsewhere BLOCKS",
               rc1 == 0 and rc2 != 0 and head_count(repo) == 1, f"rc={rc1},{rc2}")
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = make_repo(tmp, guard)
        (repo / "a.md").write_text(f"line one\nabout {CLIENT} here\n")
        (repo / Path(FONTS)).parent.mkdir(parents=True)
        (repo / FONTS).write_text(f"{CLIENT},Sans Serif\n")
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
        env = dict(os.environ, HOME=str(home))
        red = subprocess.run([sys.executable, str(guard), "--scan-tracked"], cwd=repo,
                             capture_output=True, text=True, env=env)
        (repo / "a.md").write_text("line one\nabout a client here\n")
        green = subprocess.run([sys.executable, str(guard), "--scan-tracked"], cwd=repo,
                               capture_output=True, text=True, env=env)
        allout = (red.stdout + red.stderr + green.stdout + green.stderr).lower()
        record("REGRESSION: --scan-tracked counts 1 then 0, path:line only, no term printed",
               red.returncode == 1 and "a.md:2" in red.stdout and "1 tracked line" in red.stdout
               and FONTS not in red.stdout and green.returncode == 0
               and "0 tracked line" in green.stdout and CLIENT.lower() not in allout,
               f"rc={red.returncode},{green.returncode}")

    # --- 14. REGRESSION: every Jev client root is a token too (ASK-2177) -------
    # 2026-09-28: 3 of the 7 roots in jev-client-roots had no client-tokens entry,
    # so the vendor path refused a project this public-repo guard let through.
    def armed_with_roots(tmp, roots_text, exclude=None, tokens=True):
        home, repo = make_repo(tmp, guard, armed=tokens)
        kipi = home / ".config" / "kipi"
        if roots_text is not None:
            (kipi / "jev-client-roots").write_text(roots_text)
        if exclude:
            (kipi / "private-terms.json").write_text(
                '{"exclude": ["%s"], "json_sources": []}' % exclude)
        return home, repo

    ROOT = "Vexmoor Labs"   # synthetic; absent from the fixture tokens file
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = armed_with_roots(tmp, f"# roots\n{ROOT.lower()}\n")
        rc, out = commit(repo, home, "ordinary",
                         {"a.md": f"notes from the {ROOT} engagement\n"})
        record("REGRESSION: a root missing from client-tokens BLOCKS in content",
               rc != 0 and head_count(repo) == 0, f"rc={rc}")
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = armed_with_roots(tmp, f"{ROOT.lower()}\n")
        rc, out = commit(repo, home, f"follow up for {ROOT}", {"a.md": "x\n"})
        record("REGRESSION: a root missing from client-tokens BLOCKS in the message",
               rc != 0 and head_count(repo) == 0, f"rc={rc}")
    # PR #1114 review round 1: a two-word root reaches a public repo as a slug,
    # a folder name or a launchd label far more often than as prose.
    slug = ROOT.lower().replace(" ", "-")
    for label, text in (("hyphen", f"see {slug}/instance.json\n"),
                        ("underscore", f"fixture {slug.replace('-', '_')}_alert.json\n"),
                        ("dotted label", f"com.{slug}.agent\n")):
        with tempfile.TemporaryDirectory() as tmp:
            home, repo = armed_with_roots(tmp, f"{ROOT.lower()}\n")
            rc, out = commit(repo, home, "ordinary", {"a.md": text})
            record(f"REGRESSION: a two-word root in its {label} spelling BLOCKS",
                   rc != 0 and head_count(repo) == 0, f"rc={rc}")
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = armed_with_roots(tmp, f"{ROOT.lower()}\n", tokens=False)
        rc, out = commit(repo, home, "ordinary", {"a.md": f"{ROOT} notes\n"})
        record("roots alone (no client-tokens) still arm the guard",
               rc != 0 and head_count(repo) == 0, f"rc={rc}")
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = armed_with_roots(tmp, f"{ROOT.lower()}\n")
        rc, out = commit(repo, home, "ordinary",
                         {"a.md": f"the {ROOT}mith tool is ordinary\n"})
        record("a root inside a longer ordinary word passes (word boundary)",
               rc == 0 and head_count(repo) == 1, f"rc={rc}")
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = armed_with_roots(tmp, f"{ROOT.lower()}\n", exclude=ROOT.lower())
        rc, out = commit(repo, home, "ordinary", {"a.md": f"{ROOT} notes\n"})
        record("a root recorded as excluded in private-terms.json passes",
               rc == 0 and head_count(repo) == 1, f"rc={rc}")
    # PR #1145 review: a live root that is a bare dictionary word was armed and
    # refused commits re-adding this repo's own words. Roots now get the same
    # skip deal_slugs() uses; a non-dictionary one-word root still arms.
    WORD_ROOT, ODD_ROOT = "harbor", "vexmoor"   # synthetic
    guard = with_words
    roots_text = f"# roots\n{WORD_ROOT}\n{ODD_ROOT}\n"
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = armed_with_roots(tmp, roots_text)
        rc, out = commit(repo, home, f"the {WORD_ROOT} launchd label",
                         {"a.md": f"com.{WORD_ROOT}.sweep and the {WORD_ROOT} gate\n"})
        record("REGRESSION: a root that is a bare dictionary word passes",
               rc == 0 and head_count(repo) == 1, f"rc={rc}")
    for label, msg, files in (
            ("content", "ordinary", {"a.md": f"{ODD_ROOT} notes\n"}),
            ("message", f"follow up {ODD_ROOT}", {"a.md": "x\n"})):
        with tempfile.TemporaryDirectory() as tmp:
            home, repo = armed_with_roots(tmp, roots_text, tokens=False)
            rc, out = commit(repo, home, msg, files)
            record(f"a non-dictionary one-word root still BLOCKS ({label})",
                   rc != 0 and head_count(repo) == 0, f"rc={rc}")
    guard = tracked
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = armed_with_roots(tmp, None)
        rc1, _ = commit(repo, home, "ordinary", {"a.md": f"{ROOT} notes\n"})
        rc2, _ = commit(repo, home, "ordinary", {"b.md": f"about {CLIENT}\n"})
        record("no roots file keeps today's behaviour: tokens only, no crash",
               rc1 == 0 and rc2 != 0 and head_count(repo) == 1, f"rc={rc1},{rc2}")
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = armed_with_roots(tmp, None)
        (home / ".config" / "kipi" / "jev-client-roots").mkdir()   # unreadable as a file
        rc, out = commit(repo, home, "ordinary", {"b.md": f"about {CLIENT}\n"})
        record("an unreadable roots file is never a crash; tokens still BLOCK",
               rc == 1 and "Traceback" not in out and head_count(repo) == 0,
               f"rc={rc}")
    # Merge of ASK-2177 with ASK-7002: hits() flags a root in slug spelling, so
    # --redact must mask that spelling too, or it leaves the review post.
    with tempfile.TemporaryDirectory() as tmp:
        home, _ = armed_with_roots(tmp, f"{ROOT.lower()}\n")
        p = subprocess.run([sys.executable, str(guard), "--redact"],
                           input=f"see {slug}/x and {slug.replace('-', '_')}.json\n",
                           capture_output=True, text=True,
                           env=dict(os.environ, HOME=str(home)))
        record("REGRESSION: --redact masks a root in its slug spellings",
               p.returncode == 0 and "vexmoor" not in p.stdout.lower()
               and p.stdout.count("[client]") == 2, p.stdout.strip())

    # --- 15. REGRESSION: merging public main re-scans only what main lacks ------
    # 2026-12-13, PR #1114: main already held listed terms, so merging origin/main
    # into a branch was refused for text the merge does not make public.
    def merge_main(tmp, publish=True, extra=None):
        home, repo = make_repo(tmp, guard)
        g = lambda *a: subprocess.run(["git", *a], cwd=repo, check=True,
                                      capture_output=True)
        commit(repo, home, "base", {"base.md": "x\n"})
        g("branch", "-M", "main")
        g("checkout", "-q", "-b", "feature")
        commit(repo, home, "feature work", {"f.md": "feature\n"})
        g("checkout", "-q", "main")
        # Fixture: main already carries the term (it predates the token). Set up
        # with -n because the hook would refuse it; the merge below runs the hook.
        (repo / "m.md").write_text(f"old text about {CLIENT}\n")
        g("add", "m.md")
        g("commit", "-q", "-n", "-m", "main gains a line")
        if publish:
            g("update-ref", "refs/remotes/origin/main", "main")
        g("checkout", "-q", "feature")
        g("merge", "-q", "--no-ff", "--no-commit", "main")
        return commit(repo, home, "merge main", extra), repo, home
    with tempfile.TemporaryDirectory() as tmp:
        (rc, out), repo, _ = merge_main(tmp)
        record("REGRESSION: merging origin/main that already holds a term passes",
               rc == 0, f"rc={rc} {out.strip()[-120:]}")
    with tempfile.TemporaryDirectory() as tmp:
        (rc, out), repo, _ = merge_main(tmp, extra={"r.md": f"resolved for {CLIENT}\n"})
        record("a merge of main that ADDS a term in its resolution still BLOCKS",
               rc != 0, f"rc={rc}")
    with tempfile.TemporaryDirectory() as tmp:
        (rc, out), repo, _ = merge_main(tmp, publish=False)
        record("merging a ref NOT on origin/main keeps the strict HEAD diff (BLOCKS)",
               rc != 0, f"rc={rc}")

    # --- ASK-7012, 2026-12-24: escapes, stored passages, agent-file texts -------
    # Every text here is made up. The passage list sits under the case's own HOME.
    PASSAGE = "the blue ladder stands behind nine quiet green doors"

    def with_passages(tmp, **kw):
        home, repo = make_repo(tmp, guard, **kw)
        d = home / "projects/consulting/q-consult/private-store/kipi-system"
        d.mkdir(parents=True)
        (d / "passages.txt").write_text(f"# made up\n{PASSAGE}\n")
        return home, repo

    def case(name, files, blocks, message="ordinary message", setup=with_passages, says=""):
        with tempfile.TemporaryDirectory() as tmp:
            home, repo = setup(tmp)
            rc, out = commit(repo, home, message, files)
            record(name, (rc != 0) is blocks and says in out, f"rc={rc} {out.strip()[-160:]}")

    esc = "\\u%04x" % ord(CLIENT[0]) + CLIENT[1:]
    case("a name whose first letter is a JSON escape BLOCKS", {"a.json": f'{{"x": "{esc}"}}\n'}, True)
    case("a name right after a \\n escape BLOCKS", {"a.json": f'{{"x": "one\\n{CLIENT}"}}\n'}, True)
    case("a name after a path backslash still BLOCKS", {"a.md": f"dir\\{CLIENT}\n"}, True)
    case("an escape that spells no name passes", {"a.json": '{"x": "\\u0041pple\\npie"}\n'}, False)

    case("a stored passage BLOCKS", {"a.md": f"so {PASSAGE}.\n"}, True, says="1 passage(s)")
    case("a stored passage wrapped over two lines BLOCKS",
         {"a.py": "# the blue ladder stands behind\n# nine quiet, green doors\n"}, True)
    case("a stored passage in the message BLOCKS", {"a.md": "x\n"}, True, message=f"why: {PASSAGE}")
    case("most of a stored passage passes", {"a.md": "the blue ladder stands behind nine doors\n"}, False)
    case("the refusal does not repeat the passage", {"a.md": PASSAGE + "\n"}, True, says="stay there")
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = with_passages(tmp)
        _, out = commit(repo, home, "m", {"a.md": PASSAGE + "\n"})
        record("...measured: no word run of it is printed", "blue ladder" not in out, out.strip()[-160:])
    case("no passage list passes, and says so", {"a.md": PASSAGE + "\n"}, False, setup=lambda t: make_repo(t, guard),
         says="passages not checked")

    def proposal(agent, insert):
        return {"p.json": json.dumps({"edits": [{"file": f".claude/agents/{agent}.md", "op": "insert_before",
                                                 "anchor": "## X", "insert": insert}]}, indent=1)}
    prose = "word " * 40
    case("a rule text for a business agent BLOCKS", proposal("sal", prose), True, says="p.json")
    case("an amount for a business agent BLOCKS", proposal("cole", "Ask $123."), True)
    case("a tool line for a business agent passes", proposal("amber", "tools: Read, Grep"), False)
    case("a rule text for an engineering agent passes", proposal("sana", prose), False)
    case("a business agent's file BLOCKS",
         {"tests/fixtures/x.md": "---\nname: saul\ndescription: d\n---\nshort\n"}, True)
    case("an engineering agent's file passes", {"x.md": "---\nname: sana\n---\n" + prose + "\n"}, False)
    case("a page that only talks of an agent passes", {"x.md": "We asked.\n\nname: sal\n"}, False)
    case("the trailer still lets a decided text through", proposal("sal", prose), False,
         message=f"m\n\n{SKIP_TOKEN}: decided")

    failed = [n for n, ok in results if not ok]

    print()
    if failed:
        print(f"client-name-guard self-test: {len(failed)} FAILED")
        return 1
    print(f"client-name-guard self-test: all {len(results)} cases passed")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--against", type=Path, default=GUARD,
                    help="guard implementation to test (for the negative self-test)")
    sys.exit(main(ap.parse_args().against))
