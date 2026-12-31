#!/usr/bin/env python3
"""Ask Kimi which code does the ticket's work, then prove every cited line (ASK-3829)."""
import argparse
import hashlib
import json
import os
import pwd
import re
import signal
import sys
import tempfile
import time
from contextlib import suppress
from pathlib import Path
from subprocess import PIPE, STDOUT, Popen, TimeoutExpired, run

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from code_list import clean, describe_files, format_list, read_files, remaining, snippet

FIRST_QUESTION = """%(list)s

Above is a list of all scripts of a repository, with their functions and the first line of what each says it does.
This is the new thing to build:

  %(text)s

Which existing code may already do this, or a large part of it? Judge by what the code does, not by its name.
Name at most 8 functions, best first, spread over different scripts when more than one could do it. For a script whose
body has no fitting function use "" as function. Copy file and function exactly from the list.
"new" is false only when the text names existing code (a script, a function, a file) and asks to change, repair or
remove it. A text that says what should happen, and names no code, is new: true, also when it sounds like a repair.
Answer with JSON only: {"new":true,"candidates":[{"file":"..","function":".."}]}. An empty list is a good answer."""

SECOND_QUESTION = """%(code)s

Above is existing code from the repository, each line with its number. This is the new thing to build:

  %(text)s

For each piece decide from the code itself if it already does this thing. Use "does" only when it does the thing
itself. Use "part" only when the builder of the new thing would call this code or extend it and get a real part of the
thing from it as it stands. Leave out code that only touches the same subject, and code that does something similar for
another purpose.
Copy one code line that proves it, exactly, with its number. Say in one sentence what is missing.
Answer with JSON only: {"hits":[{"file":"..","line":0,"code":"..","does":"does","missing":".."}]}. "does" is "does" or
"part". No hits is a good answer."""

MODEL = "bedrock:us.moonshotai.kimi-k3.1"


def _door(prompt, key, deadline):
    """The model's JSON object that holds a list under `key`. TERM first, so the door can clean up."""
    door = os.environ.get("KIPI_CODE_ASK_DOOR") or str(HERE / "fleet-run.sh")
    with tempfile.NamedTemporaryFile("w") as question:
        print(prompt, file=question, flush=True)
        command = ["bash", door, "ask", "--model", MODEL, "--prompt-file", question.name]
        process = Popen(command, stdout=PIPE, stderr=STDOUT, text=True, start_new_session=True)
        try:
            output = process.communicate(timeout=remaining(deadline))[0]
        except TimeoutExpired:
            os.killpg(process.pid, signal.SIGTERM)
            with suppress(TimeoutExpired):
                process.communicate(timeout=5)
            with suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, signal.SIGKILL)
            raise
    if process.returncode:
        raise ValueError((output.strip().splitlines() or ["the door failed"])[-1])
    for match in re.finditer("{", output):
        with suppress(ValueError):
            value = json.JSONDecoder().raw_decode(output[match.start():])[0]
            if isinstance(value.get(key), list):
                return value
    raise ValueError("the answer is no JSON")


def _shown_functions(candidates, described):
    """The named functions that are really on the list."""
    shown = []
    for candidate in candidates[:8]:
        if isinstance(candidate, dict):
            path, function = str(candidate.get("file")), str(candidate.get("function") or "")
            if path in described and (not function or function in described[path][1]):
                shown.append((path, function))
    if candidates and not shown:
        raise ValueError("no function the model named is on the list")
    return shown


def _checked_hits(named, files, shown):
    """The hits whose quoted code really stands on the named line of a file that was shown."""
    hits = []
    for hit in named:
        if not isinstance(hit, dict) or str(hit.get("file")) not in dict(shown):
            continue
        lines, line, proof = files[hit["file"]].splitlines(), hit.get("line"), str(hit.get("code") or "")
        actual = clean(lines[line - 1]) if type(line) is int and 0 < line <= len(lines) else ""
        if len(clean(proof)) >= 4 and clean(proof) in actual and hit.get("does") in ("does", "part"):
            hits.append({"file": hit["file"], "line": line, "does": hit["does"],
                         "missing": clean(str(hit.get("missing") or ""))})
    if named and not hits:
        raise ValueError("no line the model named is real")
    return hits


def _ask(repo, ref, text, deadline):
    """Which functions could do it, then the code of those."""
    files = read_files(repo, ref, remaining(deadline))
    described = describe_files(files)
    pick = _door(FIRST_QUESTION % {"list": format_list(described), "text": text}, "candidates", deadline)
    changes = pick.get("new") is False
    shown = [] if changes else _shown_functions(pick["candidates"], described)
    if not shown:
        return {"answer": "none", "why": "the text changes existing code" if changes else "", "hits": []}
    code = "\n\n".join(f"FILE {path}, FUNCTION {name or '(script body)'}:\n{snippet(path, name, files[path])}"
                       for path, name in shown)
    named = _door(SECOND_QUESTION % {"code": code, "text": text}, "hits", deadline)["hits"]
    hits = _checked_hits(named, files, shown)
    kinds = [hit["does"] for hit in hits]
    return {"answer": "does" if "does" in kinds else "part" if kinds else "none", "why": "", "hits": hits}


def _stem(text):
    """Where the answers for a text are. The worker sends a ticket cut and with a line end, the sweep sends it whole."""
    state = Path(os.environ.get("KIPI_STATE_DIR") or (Path.home() / ".local/state/kipi"))
    return state / "code-ask" / hashlib.sha256(text.strip()[:4000].strip().encode()).hexdigest()


def _read(path):
    with suppress(OSError, ValueError):
        return json.loads(path.read_text())


def _save(path, result):
    with suppress(OSError):   # a full disk costs a second question, not the answer
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f".{os.getpid()}")
        temporary.write_text(json.dumps(result))
        os.replace(temporary, path)


def for_step0(repo, ref, text):
    """answer(), kept as the one that decides the ticket: the sweep does not know the repository,
    and a question about another one must not stop the ticket or let it through."""
    result = answer(repo, ref, text)
    if result["answer"] != "not checked":
        _save(Path(f"{_stem(text)}.json"), result)
    return result


def saved(text):
    """The answer step 0 kept for this text; no model is asked."""
    return _read(Path(f"{_stem(text)}.json"))


def _in_a_test():
    marked = os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("KIPI_TEST") == "1"
    return marked or os.path.realpath(Path.home()) != os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)


def answer(repo, ref, text, seconds=180):
    """The saved answer or a new one. Every failure is "not checked", with its reason, and is not saved."""
    try:
        deadline = time.monotonic() + seconds
        if not text.strip():
            raise ValueError("no text to check")
        if _in_a_test() and not os.environ.get("KIPI_CODE_ASK_DOOR"):
            raise ValueError("a test never reaches the model")
        origin = run(["git", "-C", repo, "remote", "get-url", "origin"], capture_output=True, text=True,
                     timeout=remaining(deadline)).stdout.strip() or os.path.realpath(repo)
        path = Path(f"{_stem(text)}-{hashlib.sha256(f'{origin} {ref}'.encode()).hexdigest()[:12]}.json")
        result = _read(path)
        if result is None:
            result = _ask(repo, ref, text.strip()[:4000], deadline)
            _save(path, result)
        return result
    except Exception as error:   # a search that fails never stops a ticket
        why = f"no answer in {seconds} seconds" if isinstance(error, TimeoutExpired) else str(error)
        return {"answer": "not checked", "why": why, "hits": []}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=str(HERE.parents[2]))
    parser.add_argument("--ref", default="origin/main")
    parser.add_argument("--seconds", type=int, default=180)
    args = parser.parse_args(argv)
    result = answer(args.repo, args.ref, sys.stdin.read(), args.seconds)
    lines = [result["answer"] + (f": {result['why']}" if result["why"] else "")]
    for hit in result["hits"]:
        hint = "maybe related, look before you build: " if hit["does"] == "part" else ""
        lines.append(f"{hit['does']} {hit['file']}:{hit['line']} {hint}{hit['missing']}")
    print("\n".join(lines))
    return 75 if result["answer"] == "not checked" else 0


if __name__ == "__main__":
    raise SystemExit(main())
