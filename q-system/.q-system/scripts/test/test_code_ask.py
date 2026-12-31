#!/usr/bin/env python3
"""code_ask.py: which existing code already does this (ASK-3829). A stand-in door, never a model."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

S = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(S))
import code_ask  # noqa: E402
FAILS = []
TEXT = "Light a lamp again when it goes out\n\nNobody notices today."
CODE = '"""Looks after the lamps."""\n\n\ndef relight(lamp):\n    """Lights a lamp that went out."""\n    return lamp.on()\n'
DOOR = """#!/bin/bash
echo call >> "$FAKE/calls"; trap 'echo > "$FAKE/ended"; exit 1' TERM
while [ $# -gt 0 ]; do [ "$1" = --prompt-file ] && cat "$2" > "$FAKE/prompt.$(wc -l < "$FAKE/calls" | tr -d ' ')"; shift; done
[ -f "$FAKE/slow" ] && sleep 30
[ -f "$FAKE/down" ] && { echo "bedrock is unreachable"; exit 75; }
echo "bedrock_review: a model ran 0 commands"
cat "$FAKE/answer.$(wc -l < "$FAKE/calls" | tr -d ' ')"
"""


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {name}")
    if not ok:
        FAILS.append(name)
        print(f"       {str(detail)[:500]}")


def world(td, *answers):
    w = Path(tempfile.mkdtemp(dir=td))
    (w / "repo").mkdir()
    (w / "repo" / "lamps.py").write_text(CODE)
    g = ["git", "-C", str(w / "repo"), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    for a in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-q", "-m", "x"]):
        subprocess.run(g + a, check=True)
    (w / "door").write_text(DOOR)
    for i, a in enumerate(answers, 1):
        (w / f"answer.{i}").write_text(a if isinstance(a, str) else json.dumps(a))
    env = dict(os.environ, FAKE=str(w), KIPI_CODE_ASK_DOOR=str(w / "door"), KIPI_STATE_DIR=str(w / "state"))
    return w, env


def ask(w, env, *more, repo=None, text=TEXT):
    p = subprocess.run([sys.executable, str(S / "code_ask.py"), "--repo", str(repo or w / "repo"), "--ref", "main", *more],
                       input=text, capture_output=True, text=True, env=env, timeout=60)
    return p.returncode, p.stdout.strip()


def step0(env, *more):
    out = subprocess.run([sys.executable, str(S / "ticket_step0.py"), "--issue", "ASK-1", *more], input=TEXT + "\n",
                         capture_output=True, text=True, env=env, timeout=60)
    return out.returncode, json.loads(out.stdout)


PICK = {"new": True, "candidates": [{"file": "lamps.py", "function": "relight"}]}


def hit(does="does", line=6, code="return lamp.on()", file="lamps.py"):
    return {"hits": [{"file": file, "line": line, "code": code, "does": does, "missing": "nothing"}]}


def main():
    with tempfile.TemporaryDirectory() as td:
        w, env = world(td, PICK, hit())
        rc, out = ask(w, env)
        check("code that does it is named with file and line", (rc, out.split("\n")[0]) == (0, "does") and "lamps.py:6" in out, out)
        one, two = ((w / f"prompt.{i}").read_text() for i in (1, 2))
        check("the list comes first, the question last, and then the code itself with line numbers",
              0 < one.find("Lights a lamp that went out") < one.find("Nobody notices today") and "6:     return lamp.on()" in two)
        check("the same text is answered from the saved answer", ask(w, env) == (rc, out) and (w / "calls").read_text() == "call\n" * 2)
        check("an answer another caller asked for, maybe about another repository, decides no ticket", step0(env)[0] == 0)
        step0(env, "--ask", str(w / "repo"), "--ref", "main")
        rc, got = step0(env)
        check("step 0 stops on the saved answer without a question, so the sweep keeps the label",
              rc == 3 and got["cites"] == ["lamps.py:6"] and "lamps.py:6" in got["comment"]
              and (w / "calls").read_text() == "call\n" * 2, got)
        os.environ["KIPI_STATE_DIR"] = env["KIPI_STATE_DIR"]
        check("another script reads the saved answer, also when the text ends otherwise",
              (code_ask.saved(TEXT + "\n") or {}).get("answer") == "does" and code_ask.saved("Another text") is None)
        check("a ref that is not there gets no saved answer", ask(w, env, "--ref", "gone")[0] == 75)
        ask(w, env, repo=world(td)[0] / "repo")
        check("the same text about another repository is asked again", (w / "calls").read_text().count("call") > 2)

        for name, bad in (("a line that says something else", hit(line=5)), ("a line past the end", hit(line=600)),
                          ("a file that is not there", hit(file="gone.py")), ("an empty proof", hit(code=" ")),
                          ("no hit", {"hits": []})):
            w, env = world(td, PICK, bad)
            want = (0, "none") if name == "no hit" else (75, "not checked: no line the model named is real")
            check(f"{name}: {want[1]}", ask(w, env) == want, ask(w, env))

        w, env = world(td, PICK, hit("part"))
        check("a part is called a part, with its place", ask(w, env) == (0, "part\npart lamps.py:6 maybe related, look before you build: nothing"), ask(w, env))

        w, env = world(td, PICK, hit("part"))
        rc, got = step0(env, "--ask", str(w / "repo"), "--ref", "main")
        check("step 0 asks; a part stops nothing and is a hint for the builder",
              rc == 0 and got["hint"] == "Maybe related, look before you build: lamps.py:6" and not got["comment"], got)
        w, env = world(td, PICK, hit())
        (w / "down").write_text("")
        rc, got = step0(env, "--ask", str(w / "repo"), "--ref", "main")
        check("Kimi down: the ticket goes on and the line says so", rc == 0 and "not checked: bedrock" in got["line"], got)

        w, env = world(td, {"new": False, "candidates": []})
        check("a ticket that changes existing code is asked once only",
              ask(w, env)[1].startswith("none") and (w / "calls").read_text().count("call") == 1)

        for name, flag, words in (("Kimi down", "down", "unreachable"), ("Kimi slow", "slow", "seconds")):
            w, env = world(td, PICK, hit())
            (w / flag).write_text("")
            rc, out = ask(w, env, "--seconds", "2")
            check(f"{name}: not checked, with the reason; a slow door may end by itself", rc == 75 and words in out
                  and out.startswith("not checked") and (w / "ended").exists() == (flag == "slow"), out)
            (w / flag).unlink()
            (w / "calls").unlink()
            check(f"{name}: nothing was saved, the next time asks again", ask(w, env)[1].startswith("does"))

        check("no text is not checked, never none", ask(w, env, text=" \n") == (75, "not checked: no text to check"))
        w, env = world(td, "no json here")
        check("an answer that is no answer is not checked", ask(w, env)[0] == 75)
        check("a test can never reach the real model",
              "a test never" in ask(w, dict(env, KIPI_TEST="1", KIPI_CODE_ASK_DOOR=""))[1])
    print(f"{'FAILED' if FAILS else 'PASS'}: {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
