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

Usage:
    client-name-guard.py --message <file>    # commit-msg: the one authoritative scan
    client-name-guard.py --redact < in > out # mask terms in text bound for a private surface
"""

import argparse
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
    r = subprocess.run(["git", "diff", "--cached", "-U0", *_public_merge_base()],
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
    return {" ".join(x.lower().split()) for x in items if isinstance(x, str)}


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


def _dictionary():
    """Every word in the system word list, lowercased; empty when there is none.

    No word list => no slug is skipped, so a host without one is stricter.
    """
    try:
        return {w.strip().lower() for w in WORDS_FILE.read_text(errors="replace").splitlines()}
    except OSError:
        return set()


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
            if slug in words:
                continue
            for spelling in (slug, re.sub(r"[-_]+", " ", slug)):
                if spelling not in out:
                    out.append(spelling)
    return out


def load_tokens():
    if not TOKENS_FILE.exists() and not ROOTS_FILE.exists():
        return None
    # AN EXCLUSION IS COMPARED IN THE SPELLING hits() MATCHES IN. Scar (ASK-2177
    # merged with ASK-7002): hits() treats `a-b` and `a b` as one name, so an
    # exclusion of `a-b` that left the `a b` token armed still blocked `a-b`.
    excluded = {_flat(x) for x in load_exclusions()}
    out = []
    lines = TOKENS_FILE.read_text().splitlines() if TOKENS_FILE.exists() else []
    for line in lines + _root_lines():
        line = " ".join(line.split("#", 1)[0].split())
        if len(line) > 3 and _flat(line) not in excluded and line.lower() not in out:
            out.append(line.lower())
    out.extend(s for s in deal_slugs()
               if len(s) > 3 and _flat(s) not in excluded and s not in out)
    return out


def _flat(s):
    """`s` lowercased with _ - . / runs as one space: the spelling hits() matches."""
    return " ".join(re.sub(r"[_\-./]+", " ", s.lower()).split())


def hits(text, tokens):
    low = text.lower()
    # A SECOND COPY WITH SEPARATORS AS SPACES, matched beside the raw text. Scar
    # (PR #1114 review): a two-word root reaches this repo as a slug, folder name
    # or launchd label (`a-b/`, `a_b.json`, `com.a-b.agent`), and a literal match
    # on "a b" missed all three. Raw text is still searched, so a token listed
    # with its separator keeps matching as before; this can only add hits.
    flat = re.sub(r"[_\-./]+", " ", low)
    found = []
    for t in tokens:
        # word-ish boundary so a token never fires inside a longer ordinary word.
        # The founder's own vocabulary getting blocked is how a gate gets turned
        # off (scar: word-lists-catch-the-founder, 12 of 58 real posts on the
        # first naive version of a list like this).
        pat = rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])"
        if re.search(pat, low) or re.search(pat, flat):
            found.append(t)
    return sorted(set(found))


REDACTED = "[client]"


def redact(text, tokens):
    """`text` with every token hit replaced by REDACTED. Same boundary rule as hits().

    Longest first, so a two-word token is replaced whole before a shorter token
    inside it can split it.
    """
    # A SPACE IN A TOKEN MATCHES ANY SEPARATOR RUN. Scar (ASK-2177 merged with
    # ASK-7002): hits() also searches a copy with _ - . / as spaces, so a root in
    # slug spelling was a hit but a raw-text redact left it in the review post.
    for t in sorted(tokens, key=len, reverse=True):
        body = r"[\s_\-./]+".join(re.escape(w) for w in t.split())
        text = re.sub(rf"(?<![a-z0-9]){body}(?![a-z0-9])", REDACTED,
                      text, flags=re.IGNORECASE)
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
    args = ap.parse_args()
    if args.redact:
        return redact_stdin()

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
    except RuntimeError as exc:
        print(f"BLOCK: cannot read the staged diff ({exc}).")
        print("Refusing rather than reporting all clear. The token list is armed,")
        print("so passing here would be an unverified claim that nothing leaked.")
        return 1

    found = [(where, hits(text, tokens))
             for where, text in (("commit message", message),
                                 ("staged content", content))]
    found = [(w, h) for w, h in found if h]
    if not found:
        return 0

    for where, names in found:
        print(f"BLOCK: client name in {where}: {', '.join(names)}")
    print("This repo is PUBLIC. Client names never go public without recorded")
    print("permission. The pattern is the post, the client is not.")
    print("  fix   : rename to a generic label (example_instance, a client engagement)")
    print(f"  intend: put '{SKIP}: <reason>' on its OWN LINE in the commit message")
    return 1


if __name__ == "__main__":
    sys.exit(main())
