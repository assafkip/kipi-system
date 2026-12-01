#!/usr/bin/env python3
"""turn_classifier: one answer to "does this turn deserve injected context?"

Shared by every UserPromptSubmit injector in this directory (voice-dna-loader.py,
lessons-inject.py, knowledge-inject.py), so they agree. An instance-local hook can
load it by path from the synced tree and must fail open when it is absent.
Tests: test_turn_classifier.py. Stdlib only. No I/O, except one appended line under
~/.config/kipi when a fleet job finds run_type.py missing (_record_failopen).

WHY (ASK-2511, 2026-10-06). Each injector had its own keyword trigger and none of
them looked at the SHAPE of the turn. A background task-notification is a block of
agent prose; it carries words like "post", "reply", "test", "fix", so all four
fired on it. Measured on one session's notification turn: voice 6,141 bytes +
lessons 11,912 + knowledge 7,589 = about 25 KB, and that session had 60+ such
turns. Nobody typed any of them. bank_corrected_post fired "Bank it" on two
notifications that held no post at all.

WHY STRUCTURE AND NOT MORE KEYWORDS. Another word list loses the same way the
old ones did: agent prose uses every word. The notification envelope, the word
count, and pasted content are properties of the turn, not of its vocabulary.

THE ONE RULE THAT OUTRANKS THE REST: a writing verb or pasted content always
means "inject". The founder's voice must never silently drop, so "write the
post" (3 words) is a writing request, not a trivial turn.

Classes:
  notification  system event, not a person. Nothing is injected.
  trivial       3 words or fewer, no writing verb, nothing pasted ("ok", "go").
  status        a short question about progress, no writing verb, nothing pasted.
  engineering   an engineering artifact (ticket id, PR number, code file, traceback,
                git) and not one writing word anywhere (ASK-6058). In his
                interactive session voice and lessons stay silent, and knowledge
                too unless the turn is a question; anywhere else the turn falls
                back to its class below.
  writing       a writing verb or pasted content. Every injector may run.
  other         everything else. Each injector applies its own trigger.

ASK-6058 KEEPS THAT RULE: any writing word anywhere, generic or surface, keeps the
turn off the engineering class (PR #972 round 1).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

# Envelopes are matched at the START of the prompt only: a person who pastes a
# notification and asks for something about it has typed text first, and that
# turn must not be silenced.

# The verbs from the ASK-2511 spec plus the surfaces that only ever mean a
# writing request. Deliberately NOT voice-dna-loader's 60-pattern list: words
# like "text", "message", "thread", "send", "offer" are status vocabulary too,
# and that overlap is what made the loader fire on progress questions.
# Two halves of one list (ASK-6058 split it, the union is unchanged). GENERIC verbs
# also have an engineering sense: "post the proof as a comment", "edit run_type.py",
# "draft PR". SURFACE words name something a person reads in his voice and have none.
_GENERIC_WRITING = (
    r"draft\w*|re-?draft\w*|write|writes|writing|written|wrote|rewrit\w*|"
    r"compose|composing|post|posts|posting|"
    # Short revision asks the voice loader always matched (PR #523 review):
    # "edit it", "polish this", "reword the opener" must never lose the voice.
    r"edit|edits|editing|revis\w*|polish\w*|rephras\w*|reword\w*|"
    r"comment|comments"
)
_CONTENT_SURFACE = (
    r"repl(?:y|ies|ying)|e-?mail\w*|dm|dms|tweet\w*|caption\w*|headline\w*|"
    r"essay|newsletter|outreach|"
    # Outreach and surface words the voice loader always matched that have no
    # status reading here (PR #523 review, round 2): "pitch it", "counter-offer".
    r"pitch|pitches|proposal|counter-?offer\w*|negotiat\w*|rebut\w*|"
    r"linkedin|substack|reddit|article|opener|cta|subject\s+line"
)
WRITING_VERB_RE = re.compile(r"(?i)\b(" + _GENERIC_WRITING + "|" + _CONTENT_SURFACE + r")\b")
# Any of these ANYWHERE keeps a turn off the engineering class. Every writing word,
# generic and surface, plus asks that are his content without a writing verb ("in
# my voice", "my talk", "the deck"). Not in WRITING_VERB_RE, so the old classes hold.
# PR #972 round 1 (major): a 300-char opening window and a surface-only list let
# "draft a post about how run_type.py cut our tokens", paste-then-"edit this" and a
# long ask ending in "LinkedIn" lose the voice. The item saves $0.22/day; a lost
# voice is never worth it, so one writing word anywhere wins.
ANY_WRITING_RE = re.compile(
    r"(?i)\b(" + _GENERIC_WRITING + "|" + _CONTENT_SURFACE
    + r"|voice|talk|talks|deck|decks|slides?|keynote|bio|blurb)\b")

# An artifact only engineering work names. Artifacts, not verbs: "fix the second
# paragraph" is a drafting ask, and a verb list loses the way the ASK-2511 lists did.
# Case-insensitive: he types "ask-6058" and "pr #12" (round 1, minor 4).
# The file alternative anchors on the ".ext" itself, never on a [\w./-]+ run before
# it: that run backtracked quadratically, 9.5s on a 32 KB "a.a.a..." line (minor 5).
ENGINEERING_MARK_RE = re.compile(
    r"(?i)\bASK-\d{2,}\b|\bPR\s*#?\d+\b|(?<![\w/])#\d{3,}\b"
    r"|(?<=[\w-])\.(?:py|sh|js|mjs|ts|tsx|json|jsonl|yml|yaml|toml|sql|rs|go)\b"
    r"|```|Traceback \(most recent call last\)|\bexit (?:code|status) \d"
    r"|\b(?:worktree|pytest|git\s+[a-z-]+|stderr|stdout)\b"
)
_COMPACTION_OPENER = "This session is being continued from a previous conversation"

# How a short progress question or ack opens. Typos stay in: "whats", "is this done/".
_STATUS_OPENERS = frozenset(
    "how what whats what's why is are was were did does do has have can could "
    "would will when where who which still done any explain status eta so "
    # Short acks and go-aheads: "go to round 3", "go with a new agent".
    "go ok okay yes yeah yep continue proceed".split()
)

TRIVIAL_MAX_WORDS = 3
# Measured on the fixture session: the longest progress question was 8 words
# ("what is making it run for 13 minutes?"); the shortest real design question
# was 9 ("Would this mechanism be different and separate from VoiceLoop?").
STATUS_MAX_WORDS = 8


# WHICH OPENERS MEAN "THE HARNESS WROTE THIS TURN" HAS ONE AUTHORITY:
# voice-stop-gate.py `_INJECTED_OPENER`, which answers the same question for the
# Stop gate and carries the scars (cross-session-message, the bare
# "[SYSTEM NOTIFICATION" opener, and command-* deliberately OUT because a
# slash-command turn is his turn). A second list here drifted within one review
# round (PR #523, consulting PR #226), so this reads that regex instead of
# keeping a copy. If it cannot load, nothing is treated as a notification and
# the reason goes to stderr: fail open, never silent.
_OPENER = None


def _injected_opener():
    global _OPENER
    if _OPENER is None:
        import importlib.util
        import sys
        try:
            path = Path(__file__).resolve().parent / "voice-stop-gate.py"
            spec = importlib.util.spec_from_file_location("_vsg_for_turn_classifier", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _OPENER = mod._INJECTED_OPENER
        except Exception as exc:
            sys.stderr.write(f"turn_classifier: voice-stop-gate opener unavailable, "
                             f"notification check OFF: {exc!r}\n")
            _OPENER = False
    return _OPENER


def is_notification(prompt: str) -> bool:
    opener = _injected_opener()
    return bool(opener) and bool(opener.match(prompt or ""))


def has_pasted_content(prompt: str) -> bool:
    s = (prompt or "").strip()
    if "<pasted_content" in s:
        return True
    # A post, an email or a transcript is multi-paragraph or multi-line. A status
    # question is one line.
    return "\n\n" in s or s.count("\n") >= 2


def has_writing_verb(prompt: str) -> bool:
    return bool(WRITING_VERB_RE.search(prompt or ""))


def is_engineering(prompt: str) -> bool:
    """An engineering artifact, and not one writing word anywhere in the prompt.

    A compaction summary is harness text that quotes the whole session, content
    sessions included: it keeps its old class. Fail direction: a missed engineering
    turn costs bytes, a content turn called engineering costs his voice, so the
    markers are artifacts and any writing word anywhere wins."""
    s = prompt or ""
    if s.lstrip().startswith(_COMPACTION_OPENER) or ANY_WRITING_RE.search(s):
        return False
    return bool(ENGINEERING_MARK_RE.search(s))


# Acks and go-aheads open a turn but are not a question.
_NOT_QUESTION = frozenset("go ok okay yes yeah yep continue proceed so".split())


def is_question(prompt: str) -> bool:
    """His lookup shape: opens with a question word or ends its first line with "?".

    knowledge-inject exists for these. "what did we promise the client about the
    audit scope for ASK-5001" names a ticket and is still a client lookup (PR #972
    round 1, minor 3), so a question keeps knowledge even on an engineering turn."""
    s = (prompt or "").strip()
    if not s:
        return False
    first = re.sub(r"[^a-z']", "", s.split()[0].lower())
    return (first in _STATUS_OPENERS and first not in _NOT_QUESTION) \
        or s.splitlines()[0].rstrip().endswith("?")


def classify(prompt: str) -> str:
    if is_notification(prompt):
        return "notification"
    if is_engineering(prompt):
        return "engineering"
    return _shape(prompt)


def _shape(prompt: str) -> str:
    """The pre-ASK-6058 class of a turn that is not a notification. should_inject()
    falls back to it for an engineering turn outside his interactive session."""
    if has_pasted_content(prompt) or has_writing_verb(prompt):
        return "writing"
    words = (prompt or "").split()
    if len(words) <= TRIVIAL_MAX_WORDS:
        return "trivial"
    if len(words) <= STATUS_MAX_WORDS and not names_something(words):
        first = re.sub(r"[^a-z']", "", words[0].lower())
        if "?" in prompt or first in _STATUS_OPENERS:
            return "status"
    return "other"


def names_something(words) -> bool:
    """A capitalised word after the first: a person, a client, a product.

    WHY (PR #523 CI): "what do we know about <Full Name>" is 7 words and opens
    with "what", so the first cut called it status and knowledge-inject went
    silent on exactly the question it exists for. A progress question names a
    duration or a step, not a proper noun. "I" and "I'm" are not names.
    """
    for w in words[1:]:
        core = re.sub(r"^[^A-Za-z]+|[^A-Za-z']+$", "", w)
        if core[:1].isupper() and core not in ("I", "I'm", "I've", "I'd", "I'll"):
            return True
    return False


# Which classes each injector stays silent on. One classifier, one table, so the
# hooks agree on WHAT a turn is and differ only where a measurement says so.
# knowledge-inject keeps "status": its own entity resolver already returned 0
# bytes on every status turn in the replay, and silencing it there only lost
# short lookups like "what did we promise her?" (PR #523 review, round 2).
_SILENT = {
    "default": frozenset({"notification", "trivial", "status"}),
    "knowledge-inject": frozenset({"notification", "trivial"}),
}


_RUN_TYPE = None


def _run_type():
    """run_type.py by path, or False when absent: fail open, say why on stderr."""
    global _RUN_TYPE
    if _RUN_TYPE is None:
        import importlib.util
        import sys
        try:
            lib = Path(__file__).resolve().parent / "run_type.py"
            spec = importlib.util.spec_from_file_location("run_type", lib)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _RUN_TYPE = mod
        except Exception as exc:
            msg = f"turn_classifier: run_type unavailable, fleet-job cut OFF: {exc!r}"
            sys.stderr.write(msg + "\n")
            try:  # hooks run 2>/dev/null; keep one visible record (PR #953 review)
                _record_failopen(msg)
            except Exception:
                pass
            _RUN_TYPE = False
    return _RUN_TYPE


def _record_failopen(msg: str) -> None:
    """Append one line to $KIPI_STATE_DIR/run-type-failopen.log, default ~/.config/kipi
    like every other KIPI_STATE_DIR reader (round-3 review). Not $TMPDIR: the PR
    reviewer deletes its TMPDIR at run end (round 2). O_NOFOLLOW: a planted symlink
    is refused, not followed. Fleet-shaped env only, run_type's predicate inlined
    because run_type is the missing piece: an interactive turn was never going to
    be cut, and one line per founder turn grew the file with nothing to say (round 3)."""
    if not ((os.environ.get("KIPI_AGENT") or "").strip()
            and (os.environ.get("CLAUDE_CODE_ENTRYPOINT") or "").strip().startswith("sdk")):
        return
    d = Path(os.environ.get("KIPI_STATE_DIR") or Path.home() / ".config" / "kipi")
    d.mkdir(parents=True, exist_ok=True)
    fd = os.open(d / "run-type-failopen.log", os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "a") as fh:
        fh.write(msg + "\n")


def should_inject(prompt: str, hook: str = "default") -> bool:
    """False means this injector stays silent on this turn."""
    # Run type before turn shape (ASK-6020): a fleet job's brief is multi-line, so
    # classify() calls it "writing" and every injector fired on every worker run.
    rt = _run_type()
    if rt and rt.skip_injection(hook):
        return False
    cls = classify(prompt)
    if cls == "engineering":
        # ASK-6058: silent only in his interactive session (run_type decides). Chief,
        # granola and a missing run_type.py get the turn's old class: fail open.
        if rt and rt.skip_engineering(hook) and not (hook == "knowledge-inject" and is_question(prompt)):
            return False
        cls = _shape(prompt)
    return cls not in _SILENT.get(hook, _SILENT["default"])


# ---------------------------------------------------------------------------
# The per-turn byte budget, split into fixed shares.
#
# WHY FIXED SHARES AND NOT A SHARED COUNTER: Claude Code runs the hooks of one
# event in parallel, as separate processes. A running total would need a file
# all three write, which is two writers on one file and a race on every turn.
# Fixed shares need no shared state and still bound the sum.
#
# Numbers measured 2026-10-06 over the real non-notification prompts of three
# sessions (see the ASK-2511 PR body). The two advisory injectors are cut to the
# size of one good item each.
#
# VOICE IS NOT CAPPED, on purpose. A 7,000-byte voice share cut the legacy
# fallback (voice-dna.md + writing-samples.md, ~42 KB) to 6,886 bytes and
# writing-samples never reached the model (PR #523 review, round 2). The
# founder's voice must never silently drop, so the budget bounds only what is
# advisory. The corpus path measured 5,981 bytes at most.
SHARES = {
    # 175 of 176 lessons fit in 5000; the largest (4,777 bytes) plus the
    # header needs 5,400, and a share that can never carry a lesson whole
    # starves it silently. Raised 5500 -> 6000 on 2026-10-31: the 27 lessons in
    # PR #585 include one of 5,021 bytes, and the guard test
    # (test_the_largest_real_lesson_fits_the_lessons_share) went red on the
    # weekly lessons PR, which would have blocked the fleet's learning from
    # shipping. 6000 leaves room for a 5,400-byte lesson.
    "lessons-inject": 6000,
    "knowledge-inject": 4000,
}
# The cap on ADVISORY bytes per turn. Voice is outside it (see above).
TURN_BYTE_CAP = sum(SHARES.values())


def cap(text: str, hook: str) -> str:
    """Trim `text` to the hook's share, at a line boundary, and SAY so.

    A silent cut reads as "that was everything". The marker names the cap and
    the ticket so a reader knows more existed.
    """
    limit = SHARES[hook]
    data = text.encode("utf-8")
    if len(data) <= limit:
        return text
    marker = f"\n[{hook}: cut at {limit} bytes, per-turn budget ASK-2511; open the source for the rest]\n"
    room = limit - len(marker.encode("utf-8"))
    head = data[:max(room, 0)].decode("utf-8", errors="ignore")
    nl = head.rfind("\n")
    if nl > room // 2:
        head = head[:nl]
    return head + marker
