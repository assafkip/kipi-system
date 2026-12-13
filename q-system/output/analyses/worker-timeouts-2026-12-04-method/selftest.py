"""Synthetic transcripts: each must land in its class, or the classifier cannot tell them apart."""
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import classify  # noqa: E402

K = dt.datetime(2026, 12, 1, 12, 30, tzinfo=dt.timezone.utc)


def iso(m):
    return (K - dt.timedelta(minutes=m)).isoformat().replace("+00:00", "Z")


def use(m, i, name, inp):
    return {"type": "assistant", "timestamp": iso(m), "message": {"content": [
        {"type": "tool_use", "id": i, "name": name, "input": inp}]}}


def res(m, i, err=False, body="fine"):
    return {"type": "user", "timestamp": iso(m), "message": {"content": [
        {"type": "tool_result", "tool_use_id": i, "is_error": err, "content": body}]}}


def case(recs):
    d = tempfile.mkdtemp()
    p = Path(d) / "s.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in recs))
    return classify.classify({"transcript": str(p), "ts": iso(0), "secs": 1800, "issue": "X",
                              "outcome": "t", "edits10": "0"})["class"]


blocked = []
for n in range(6):
    blocked += [use(8 - n, f"b{n}", "Edit", {"n": n}), res(8 - n, f"b{n}", True, "PreToolUse:Edit hook error: x")]
loop = []
for n in range(4):
    loop += [use(8 - n, f"l{n}", "Bash", {"command": "pytest x"}), res(8 - n, f"l{n}", True, "Exit code 1")]
wait = [use(9, "w", "Bash", {"command": "sleep"}), res(0, "w", True, "killed")]
ended = [use(9, "e", "Bash", {"command": "ls"}), res(9, "e"),
         {"type": "system", "subtype": "stop_hook_summary", "timestamp": iso(8)}]
prod = []
for n in range(4):
    prod += [use(8 - n, f"p{n}", "Edit", {"n": n}), res(8 - n, f"p{n}")]
want = {"blocked": blocked, "looping": loop, "waiting": wait, "producing": prod}
want_ended = case(ended)
bad = [(k, got) for k, v in want.items() if (got := case(v)) != k]
if want_ended != "waiting":
    bad.append(("waiting(turn ended)", want_ended))
print("selftest:", "PASS" if not bad else f"FAIL {bad}")
sys.exit(1 if bad else 0)
