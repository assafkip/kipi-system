#!/usr/bin/env python3
"""Block a client name from reaching a PUBLIC repo, in staged content or the message.

Scar (2026-08-13): a pre-push scan of 15 commits found a captured production
alert sitting in a test fixture that carried a CLIENT NAME and the founder's
absolute home path, plus two commit subjects naming clients. This repo is public
with 102 stars and 23 forks. gitleaks passed all of it, because a client name is
not a secret in the credential sense. Nothing else looked.

The offending strings are described by CLASS above and deliberately NOT quoted
here. Quoting them would republish the exact data this file exists to keep out
of a public repo -- and this file is on the guard's own exclusion list, so
nothing would have stopped it. That is not hypothetical: for one commit this
docstring did quote them verbatim, which put a client name and a real home path
back into the public tree and tripped validate-separation.py's skeleton sweep
(caught 2026-08-14, ASK-746). A privacy exclusion names the data class, never
the data.

Two of those were already public and could not be recalled: rewriting history
does not remove objects that 23 forks already hold, and GitHub keeps dangling
commits reachable by SHA. So the only fix that pays is preventing the next one.

## The list never ships

Putting client names in a public repo to block client names is self-defeating.
The token list lives OUTSIDE the repo at ~/.config/kipi/client-tokens, one token
per line, '#' comments allowed. It is read at hook time and never committed.

Absent list => WARN and pass, never block. A fresh clone by someone who is not
the founder has no clients to protect, and a gate that fails closed on a missing
local file blocks every contributor for nothing (scar: a-hook-that-fails-closed-
on-a-missing-script-blocks-the-fix-too).

## Bypass

Intentional (a public case study with recorded permission): put the bypass token
on its OWN LINE in the commit message, optionally with a reason:

    client-name-guard-skip: case study, permission recorded 2026-08-01

Naming the token in prose bypasses nothing. The guard reads a TRAILER, not a
mention, and the line must start at column 0 so an indented quote of this very
docstring is not an invocation.

## One stage, and why (ASK-747)

There is ONE scan and it runs at commit-msg. That is the only stage where both
facts hold at once:

  * the REAL message for THIS commit arrives as the argument -- no persistence,
    no cross-commit leak, and it is present for `git commit -m` exactly as for an
    editor commit;
  * `git diff --cached` still returns the staged content, because the commit
    object does not exist yet.

The previous shape ran a second scan at pre-commit. That stage cannot see the
message, so it could not honour a legitimate bypass, and the first fix attempt
(PR #194) tried to reach the message through $GIT_DIR/COMMIT_EDITMSG. Both
consequences were measured, not argued:

  * COMMIT_EDITMSG PERSISTS from the previous commit, so a legitimate bypass in
    commit N authorised the scan of commit N+1 -- a client name passed;
  * COMMIT_EDITMSG is ABSENT at pre-commit for `git commit -m`, so the documented
    bypass did not exist there at all, which routes an author to --no-verify and
    disarms every other hook in the repo.

Earlier feedback is not worth a gate that contradicts its own escape hatch.

## Deal slugs (ASK-7002)

The token set also holds the slug of every client-registry row with a recorded
contact, read from the registry that private-terms.json names. See deal_slugs().

## Three readings beside the names (ASK-7012, 2026-12-24)

The guard knew names only, and only as typed. So it also:
  * reads a string escape as the letter it stands for (_views);
  * refuses a passage the store lists (stored_passages): text this repo no
    longer holds must not come back, whatever words it uses;
  * refuses the text of a business agent's file (agent_texts), as a file or as an
    edit in a proposal. Those files belong in the store, not here.

Usage:
    client-name-guard.py --message <file>    # commit-msg: the one authoritative scan
    client-name-guard.py --redact < in > out # mask terms in text bound for a private surface
    client-name-guard.py --scan-tracked      # path:line of every tracked line naming a term
"""

import argparse
import functools
import json
import os
import re
import subprocess
import sys
from pathlib import Path

TOKENS_FILE = Path.home() / ".config" / "kipi" / "client-tokens"
SOURCES_FILE = Path.home() / ".config" / "kipi" / "private-terms.json"
# The Jev vendor path's client roots (jev_backlog_rank.py ROOTS_FILE), unioned in
# (ASK-2177). Scar, 2026-09-28: 3 of its 7 roots had no client-tokens entry, so a
# name the vendor path refused went into this PUBLIC repo unchecked. Optional
# here: a missing or unreadable file adds nothing and never crashes.
ROOTS_FILE = Path.home() / ".config" / "kipi" / "jev-client-roots"
# Passages this repo no longer holds, one per line, kept in the private store beside
# the files they come from. Absent => a note and no passage check: a fresh clone has
# no store. HOME-relative on purpose, with no environment switch: a variable that
# points this elsewhere would be a silent way to turn the check off.
PASSAGES_FILE = (Path.home() / "projects" / "consulting" / "q-consult" / "private-store"
                 / "kipi-system" / "passages.txt")
SKIP = "client-name-guard-skip"

# A BYPASS IS AN ACT, NOT A WORD (ASK-747).
#
# This was `if SKIP in text`, which cannot tell an author INVOKING the bypass
# from prose that merely NAMES it. The guard's own introducing commit proved it:
# that message documented the token, both stages printed `bypassed`, and the
# guard never scanned the commit that introduced it.
#
# ANCHORED AT COLUMN 0, deliberately. Allowing leading whitespace would let an
# indented quote of the usage docstring above count as an invocation -- the same
# mention-vs-use confusion one level down. Anchoring also means a git comment
# line cannot match, without needing a claim about when git strips them (it does
# NOT strip them for `git commit -m`, so a rule that relied on that would be
# wrong).
_BYPASS_LINE = re.compile(rf"^{re.escape(SKIP)}(?::[ \t]*\S.*?)?[ \t]*$")


# PATHS THE GUARD DOES NOT READ, each with the evidence (ASK-7012). A path here is
# never a client reference by what it IS, not by what it happens to say today.
#   * google-fonts.csv (two vendored copies): the upstream Google Fonts catalogue.
#     One family name in it equals a deal slug. A font name in a font list names
#     a typeface, not a client, and editing a vendored catalogue would fork it.
EXCLUDED_PATHS = (
    "plugins/kipi-design/skills/ui-ux-pro-max/data/google-fonts.csv",
    "plugins/kipi-design/skills/ui-ux-pro-max/src/data/google-fonts.csv",
)


def bypass_reason(message):
    """The trailer authorising a bypass, or None.

    Reads the MESSAGE ONLY. Content is never consent: a diff can contain any
    text at all, including this file, which is exactly how the pre-commit stage
    used to disarm itself (it tested the skip token against its own staged
    diff, so any commit touching a file containing the token was unscanned).
    """
    for line in (message or "").splitlines():
        if _BYPASS_LINE.match(line):
            return line.strip()
    return None


def _public_merge_base():
    """[MERGE_HEAD] when this commit merges a ref already on origin/main, else [].

    A MERGE OF PUBLIC MAIN PUBLISHES ONLY WHAT MAIN LACKS. Scar, 2026-12-13 (PR
    #1114, ASK-2177): merging origin/main into a branch diffed the index against
    HEAD, so every line main gained since the branch point was scanned as new.
    Main already held listed terms in 43 files (most predate their token), and the
    merge was refused for text this commit does not make public. Diffing against
    MERGE_HEAD still scans the branch's own lines and every conflict resolution.
    Only a MERGE_HEAD that is an ancestor of origin/main qualifies: merging a
    local, never-pushed branch keeps the strict HEAD diff.
    """
    def ok(*args):
        return subprocess.run(["git", *args], capture_output=True).returncode == 0
    if ok("rev-parse", "-q", "--verify", "MERGE_HEAD") and \
            ok("merge-base", "--is-ancestor", "MERGE_HEAD", "origin/main"):
        return ["MERGE_HEAD"]
    return []


def staged_added_lines():
    """Added lines of the staged diff, still readable at commit-msg time.

    The commit object does not exist yet, so --cached IS this commit's content.
    Only ADDED lines: a diff that REMOVES a client name is the fix, not the
    defect. Fails CLOSED -- we only reach here with an armed token list, and a
    guard that cannot see what is being committed must not report all clear.
    """
    # DECODE WITH REPLACEMENT, NOT STRICTLY. `text=True` decodes as UTF-8 with
    # errors="strict", and one undecodable byte anywhere in the diff raises
    # UnicodeDecodeError -- which is not "no client name found", it is the guard
    # dying and taking the commit with it. Hit 2026-08-29 merging origin/main:
    # main deletes a scratch tree that had loose git objects (zlib bytes) checked
    # into it, git renders those deletions inline, and the commit became
    # impossible with a traceback rather than a verdict. Replacement is the right
    # trade for THIS check: the tokens are ASCII, so a run of undecodable bytes
    # can only ever have hidden an ASCII name that was already unreadable as
    # text, while strict decoding hid the whole rest of the diff behind one byte.
    r = subprocess.run(["git", "diff", "--cached", "-U0", *_public_merge_base(), "--", "."]
                       + [f":(top,exclude){x}" for x in EXCLUDED_PATHS],
                       capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "git diff --cached failed")
    return "\n".join(l for l in r.stdout.splitlines()
                      if l.startswith("+") and not l.startswith("+++"))


def load_exclusions():
    """Exact spellings the private config records as NOT private (ASK-2058).

    Scar, 2026-10-22: the scrub of this repo could not be committed. One token
    in client-tokens is the founder's own PUBLIC repo name, left over from an
    older layout, so any commit whose added lines mention that repo was refused.
    The decision that it is not private was already recorded, with its reason,
    in the `exclude` list of ~/.config/kipi/private-terms.json; this guard just
    never read it. An exclusion drops EXACTLY the spelling listed, nothing
    derived from it. A missing or unreadable config means no exclusions, so a
    broken file can only make the gate stricter, never quieter.
    """
    try:
        cfg = json.loads(SOURCES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    items = cfg.get("exclude") if isinstance(cfg, dict) else None
    if not isinstance(items, list):
        return set()
    # SEPARATOR-INSENSITIVE, because matching is (ASK-7012): once `-`, `_` and
    # space are one class, `a-b` and `a b` are the same token, and an exclusion
    # of one spelling that left the other armed could never take effect.
    return {_norm(x) for x in items if isinstance(x, str)}


def _norm(x):
    """One spelling per token: lowercased, every run of `-`, `_`, space as one space."""
    return " ".join(re.split(r"[-_\s]+", x.lower().strip())).strip()


def _root_lines():
    """Lines of ROOTS_FILE, or [] when it is absent or unreadable.

    Same spelling rule as jev_backlog_rank._norm (_ - / become spaces), so a root
    written as a folder name matches the name in prose.
    """
    try:
        text = ROOTS_FILE.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return []
    return [re.sub(r"[_\-/]+", " ", l) for l in text.splitlines()]


def _registry_paths():
    """The client registries private-terms.json already names (records == "clients").

    The path lives in the private config, never in this public file. Unreadable
    config => no registry => no slugs; the hand-kept token list still arms the gate.
    """
    try:
        cfg = json.loads(SOURCES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for src in (cfg.get("json_sources") if isinstance(cfg, dict) else None) or []:
        if (isinstance(src, dict) and src.get("records") == "clients"
                and isinstance(src.get("path"), str)):
            p = Path(os.path.expanduser(src["path"]))
            if p not in out:
                out.append(p)
    return out


def _recorded_contact(row):
    """A real deal: a contact email, or a touch on record.

    Not "has a contact name". Measured 2026-12-12 on the live registry: the rows
    with only a contact NAME are hunt-list research on big public vendors, and
    their one-word slugs are product names that fill ordinary engineering text.
    """
    if row.get("last_touch") or row.get("touch_history"):
        return True
    return any(isinstance(c, dict) and c.get("email")
               for c in (row.get("contacts") or []))


WORDS_FILE = Path("/usr/share/dict/words")


@functools.lru_cache(maxsize=None)   # read once; roots and slugs both ask
def _dictionary():
    """Every word in the system word list, lowercased; empty when there is none.

    No word list => no slug is skipped, so a host without one is stricter.
    """
    try:
        return frozenset(w.strip().lower()
                         for w in WORDS_FILE.read_text(errors="replace").splitlines())
    except OSError:
        return frozenset()


def _bare_dictionary_word(spelling, words):
    """True for a one-word spelling that is a dictionary word, in any case.

    The ONE rule for derived lists (registry slugs, Jev roots). A hand-kept
    client-tokens line is never passed through it: that list is curated, and a
    dictionary-word line in it is a deliberate call. A word-boundary match cannot
    tell a bare dictionary word from ordinary text, so arming one refuses commits
    that only re-add this repo's own words (PR #1129, PR #1145).
    """
    return " " not in spelling and spelling in words


def deal_slugs():
    """Slugs of registry rows with a recorded contact, in slug and prose spelling.

    Scar, ASK-7002 (2026-12-12): the token lists held no deal slugs, so a
    prospect's slug that is a person's name went into a commit, a ledger row, a
    Linear comment and a PR comment, all unflagged. Read from the registry at
    check time so nobody hand-maintains a second list.

    A ONE-WORD SLUG THAT IS A DICTIONARY WORD IS SKIPPED, in any case. PR #1129
    round 1: one armed slug was a common first name, a proper noun in the word
    list, already in 37 tracked lines of this repo (a font name among them), so
    the gate refused commits that only re-added existing text. A first name alone
    is not a name a word-boundary match can tell from ordinary text; the
    two-word form of a person's slug is still armed.
    """
    words = _dictionary()
    out = []
    for path in _registry_paths():
        try:
            rows = json.loads(path.read_text(encoding="utf-8")).get("clients")
        except (OSError, ValueError, AttributeError):
            continue
        for row in rows if isinstance(rows, list) else []:
            if not (isinstance(row, dict) and isinstance(row.get("slug"), str)
                    and _recorded_contact(row)):
                continue
            slug = " ".join(row["slug"].lower().split())
            if _bare_dictionary_word(slug, words):
                continue
            for spelling in (slug, re.sub(r"[-_]+", " ", slug)):
                if spelling not in out:
                    out.append(spelling)
    return out


def load_tokens():
    if not TOKENS_FILE.exists() and not ROOTS_FILE.exists():
        return None
    excluded = load_exclusions()
    out = []
    lines = TOKENS_FILE.read_text().splitlines() if TOKENS_FILE.exists() else []
    # A ROOT GETS THE deal_slugs() DICTIONARY SKIP; a client-tokens line does not.
    # PR #1145 review (2026-12-12): one live root was a 5-letter dictionary word
    # that is also a fleet instance and launchd label, in 25 tracked lines of
    # this repo, so unattended commits were refused and --redact wrote [client]
    # over ordinary findings on Linear issues that cannot be deleted.
    words = _dictionary()
    roots = [r for r in _root_lines()
             if not _bare_dictionary_word(" ".join(r.split("#", 1)[0].split()).lower(), words)]
    for line in lines + roots:
        line = " ".join(line.split("#", 1)[0].split())
        if len(line) > 3 and _norm(line) not in excluded and line.lower() not in out:
            out.append(line.lower())
    out.extend(s for s in deal_slugs()
               if len(s) > 3 and _norm(s) not in excluded and s not in out)
    return out


@functools.lru_cache(maxsize=None)
def _pattern(t):
    """A token as a regex: `-`, `_` and space are one separator class.

    Scar, ASK-7012 (2026-12-12): a two-word deal slug sat in a public test's
    FUNCTION NAME in snake_case, and the guard passed it, because it matched only
    the hyphen and space spellings. A slug is one name however it is joined.
    """
    parts = [re.escape(x) for x in re.split(r"[-_ ]+", t) if x]
    # word-ish boundary so a token never fires inside a longer ordinary word.
    # The founder's own vocabulary getting blocked is how a gate gets turned
    # off (scar: word-lists-catch-the-founder, 12 of 58 real posts on the
    # first naive version of a list like this).
    return rf"(?<![a-z0-9]){'[-_ ]+'.join(parts)}(?![a-z0-9])"


_ESCAPE_U = re.compile(r"\\+u([0-9a-fA-F]{4})")
_ESCAPE_WS = re.compile(r"\\+[nrt]")


def _views(text):
    """`text` as typed, with \\uXXXX read as its letter, and with \\n read as a space.

    Scar, ASK-7012: names were written as JSON escapes to get past this guard, and a
    test pinned that shape, so the decoded names stayed public. All views are read
    and none replaces another: in a path like `x\\name`, reading the backslash pair as
    a space would hide the very name that stands there.
    """
    out = [text]
    if "\\" in text:
        v = _ESCAPE_U.sub(lambda m: chr(int(m[1], 16)), text)
        out += [v, _ESCAPE_WS.sub(" ", v)]
    return list(dict.fromkeys(out))


def hits(text, tokens):
    views = [v.lower() for v in _views(text)]
    return sorted({t for t in tokens if any(re.search(_pattern(t), v) for v in views)})


def _words(text):
    """The words of `text`, so a passage matches however it is wrapped or quoted."""
    return re.findall(r"[a-z0-9$]+", text.lower())


@functools.lru_cache(maxsize=None)
def _passages():
    """{length: {word tuples}} of the store's list, or None when there is no list."""
    try:
        lines = PASSAGES_FILE.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return None
    out = {}
    for line in lines:
        w = tuple(_words(line))
        if w and not line.startswith("#"):
            out.setdefault(len(w), set()).add(w)
    return out


def stored_passages(text):
    """How many different stored passages `text` holds. A count, never the passage."""
    listed = _passages()
    if not listed:
        return 0
    found = set()
    for v in _views(text):
        w = _words(v)
        for n, known in listed.items():
            found |= known.intersection(zip(*(w[i:] for i in range(n))))
    return len(found)


# The agents whose files hold business text. The engineering agents (sana, ryan) and
# the design agents are not here: their proposals are ordinary work of this repo.
_BUSINESS = r"(?:sal|amber|cole|saul|josh)"
_AGENT_FILE = re.compile(rf"\.claude/agents/{_BUSINESS}\.md$")
_AGENT_HEAD = re.compile(rf"\A\s*---\n(?:.*\n){{0,20}}?name:[ \t]*{_BUSINESS}[ \t]*$", re.M)
# Measured on main, 2026-12-24: a tool-list edit adds at most 17 words to one of these
# files, a rule text at least 27 in one proposal, and most add over 100.
AGENT_EDIT_WORDS = 25


def is_agent_text(text):
    """True for a business agent's file, or a proposal that writes prose or an amount into one."""
    if _AGENT_HEAD.match(text):
        return True
    try:
        doc = json.loads(text)
    except ValueError:
        return False
    added = {}
    for e in (doc.get("edits") if isinstance(doc, dict) else None) or []:
        if isinstance(e, dict) and _AGENT_FILE.search(str(e.get("file", ""))):
            added[e["file"]] = added.get(e["file"], "") + " " + str(e.get("insert") or "")
    return any(re.search(r"\$\d", t) or len(t.split()) > AGENT_EDIT_WORDS for t in added.values())


def agent_texts():
    """Staged .json and .md files for which is_agent_text holds, by path. Whole files, not added
    lines: a proposal is only readable as a whole."""
    r = subprocess.run(["git", "diff", "--cached", "--name-only", "-z", "--diff-filter=d",
                        *_public_merge_base(), "--", "*.json", "*.md"], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="replace").strip() or "git diff --name-only failed")
    out = []
    for raw in filter(None, r.stdout.split(b"\0")):
        name = os.fsdecode(raw)
        blob = subprocess.run(["git", "show", f":0:{name}"], capture_output=True)
        if blob.returncode != 0:
            raise RuntimeError(f"git show failed for {name}")
        if is_agent_text(blob.stdout.decode("utf-8", "replace")):
            out.append(name)
    return out


REDACTED = "[client]"


def redact(text, tokens):
    """`text` with every token hit replaced by REDACTED. Same boundary rule as hits().

    Longest first, so a two-word token is replaced whole before a shorter token
    inside it can split it.
    """
    for t in sorted(tokens, key=len, reverse=True):
        text = re.sub(_pattern(t.lower()), REDACTED, text, flags=re.IGNORECASE)
    return text


def redact_stdin() -> int:
    """--redact: stdin to stdout with every token replaced (ASK-7002).

    For text that leaves this machine where a refusal would lose real work: the
    reviewer's comment on a PRIVATE repo and its findings on the Linear issue.
    Both carried a deal slug on 2026-12-12. Never prints a term, only a count on
    stderr, because this runs inside review logs. No token list => unchanged.
    """
    text = sys.stdin.read()
    tokens = load_tokens() or []
    out = redact(text, tokens)
    sys.stdout.write(out)
    n = out.count(REDACTED) - text.count(REDACTED)
    if n:
        print(f"client-name-guard: redacted {n} client/deal term occurrence(s)",
              file=sys.stderr)
    return 0


def scan_tracked() -> int:
    """--scan-tracked: every tracked line naming a term, as path:line, and a count.

    The public tree's standing exposure, which the commit-msg scan cannot see: it
    reads only lines being ADDED. Never prints a term. Exit 1 when any line hits,
    0 when none, 0 with a note when there is no token list (nothing to protect).
    """
    tokens = load_tokens()
    if not tokens:
        print("client-name-guard: no token list, nothing scanned")
        return 0
    r = subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True)
    if r.returncode != 0:
        print(f"BLOCK: git ls-files failed ({r.stderr.strip()})")
        return 1
    # One alternation over every token screens a whole file first, so the
    # per-line, per-token pass runs only on files with a hit (110s -> seconds).
    anyterm = re.compile("|".join(_pattern(t) for t in tokens))
    n = 0
    for rel in filter(None, r.stdout.split("\0")):
        if rel in EXCLUDED_PATHS:
            continue
        try:
            text = Path(rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        # A passage can span lines, so it is counted per file, with no line number.
        p = stored_passages(text)
        if p:
            n += p
            print(f"{rel}: {p} stored passage(s)")
        if not any(anyterm.search(v.lower()) for v in _views(text)):
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if hits(line, tokens):
                n += 1
                print(f"{rel}:{i}")
    print(f"client-name-guard: {n} tracked line(s) or passage(s) that do not belong here")
    return 1 if n else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    # --staged is GONE. It was a second scan at a stage that cannot see the
    # message, so it could neither honour a bypass nor be trusted to refuse one;
    # it tested the skip token against its own staged diff. One stage, one
    # verdict -- see the module docstring for the measurements behind that.
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--message", type=Path,
                      help="the commit message file (lefthook commit-msg passes {1})")
    mode.add_argument("--redact", action="store_true",
                      help="filter stdin to stdout, replacing every token")
    mode.add_argument("--scan-tracked", action="store_true",
                      help="count tracked lines naming a term (path:line only)")
    args = ap.parse_args()
    if args.redact:
        return redact_stdin()
    if args.scan_tracked:
        return scan_tracked()

    tokens = load_tokens()
    if tokens is None:
        print(f"client-name-guard: no token list at {TOKENS_FILE}, skipping "
              f"(create it, one client token per line, to arm this gate)")
        return 0
    if not tokens:
        return 0

    message = args.message.read_text() if args.message.exists() else ""

    # The bypass is decided by the message and nothing else, before any scan.
    reason = bypass_reason(message)
    if reason:
        print(f"client-name-guard: bypassed via trailer {reason!r}")
        return 0

    # BOTH SURFACES IN ONE PASS. The message and the staged content are separate
    # leak paths, and each used to be checked by a stage the other could disarm.
    try:
        content = staged_added_lines()
        agent_files = agent_texts()
    except RuntimeError as exc:
        print(f"BLOCK: cannot read the staged diff ({exc}).")
        print("Refusing rather than reporting all clear. The token list is armed,")
        print("so passing here would be an unverified claim that nothing leaked.")
        return 1

    found = [(where, hits(text, tokens))
             for where, text in (("commit message", message),
                                 ("staged content", content))]
    found = [(w, h) for w, h in found if h]
    passages = [(where, stored_passages(text))
                for where, text in (("commit message", message),
                                    ("staged content", content))]
    passages = [(w, n) for w, n in passages if n]
    if _passages() is None:
        print(f"client-name-guard: no passage list at {PASSAGES_FILE}, passages not checked")
    if not (found or passages or agent_files):
        return 0

    for where, n in passages:
        print(f"BLOCK: {n} passage(s) in {where} are in the store and stay there")
    for name in agent_files:
        print(f"BLOCK: {name} holds the text of a business agent's file; it belongs in the store")
    for where, names in found:
        print(f"BLOCK: client name in {where}: {', '.join(names)}")
    print("This repo is PUBLIC. Client names never go public without recorded")
    print("permission. The pattern is the post, the client is not.")
    print("  fix   : rename to a generic label (example_instance, a client engagement)")
    print(f"  intend: put '{SKIP}: <reason>' on its OWN LINE in the commit message")
    return 1


if __name__ == "__main__":
    sys.exit(main())
