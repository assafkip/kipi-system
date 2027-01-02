#!/usr/bin/env bash
# ASK-4608: voice-lint check_banned_phrases matched inside words, so the banned
# phrase 'one flag' fired on 'the one flagged question' and blocked the consulting
# site deploy. A phrase now matches only as whole words. Control: the phrase on its
# own, and at a sentence start, still fires.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
python3 - "$ROOT/q-system/.q-system/scripts/voice-lint.py" <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("voice_lint", sys.argv[1])
vl = importlib.util.module_from_spec(spec); spec.loader.exec_module(vl)
def hits(text, phrase):
    return [v["detail"] for v in vl.check_banned_phrases(text) if f"'{phrase}'" in v["detail"]]
P = "circling back"
assert hits("The encircling back wall fell.", P) == [], "fired inside a word"
assert hits("We were circling backwards.", P) == [], "fired inside a word"
assert len(hits("I am circling back on it.", P)) == 1, "control: whole phrase must fire"
assert len(hits("Circling back. Circling back.", P)) == 2, "control: each occurrence counts"

# ASK-4616: 'just checking in' is a PREFIX. Its common form is 'just checking into'.
P = "just checking in"
assert len(hits("Just checking into the hotel", P)) == 1, "the prefix phrase keeps its open tail"
assert len(hits("Just checking in on the deck.", P)) == 1, "control: the bare phrase still fires"
assert hits("Unjust checking in of bags.", P) == [], "it still needs its own left boundary"
assert vl.PREFIX_PHRASES <= set(vl.BANNED_PHRASES), \
    "every prefix phrase must be a banned phrase, or its pattern is never built"

print("PASS: banned phrases match whole words only, prefix phrases match their tail, controls fire")
PY
