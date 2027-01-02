#!/usr/bin/env python3
"""Refuse `echo`/`printf` piped into a reader that stops early, in a shell file under pipefail.

The readers: `grep -q`, `grep -m N`, and awk with an `exit` outside its END block.
`head` is not refused: about 100 lines use it, nearly all where the status is not read.

WHY (ASK-7854): `grep -q` exits on its first match. The writer is still writing
(bash line-buffers stdout, so a multi-line text is many writes), takes SIGPIPE, and
pipefail turns the pipeline into a failure. A TRUE MATCH READS AS "NOT FOUND".
Main went red at random this way (validate run 51307060917: the dry run printed
its whole model and the check said there was none). awk's `exit` does the same: up to
458 of 1000 runs ended 141 on 1200 lines, and under `set -e` the test died without a word.

Modes:
  (default)          fail on any hit that the baseline does not already hold
  --base REF         also fail if the baseline gained an entry since REF
  --fix [--skip F]   rewrite the simple forms to a here-string; --skip is a file
                     holding one repo path per line to leave alone
  --write-baseline   record what is left (first run; afterwards --base refuses growth)

The baseline is keyed by (file, line text, count), never by line number, so an
unrelated edit above a line does not turn it red.
"""
import argparse
import json
import os
import re
import subprocess
import sys

BASELINE = "q-system/.q-system/pipefail-grep-baseline.json"
WRITER = re.compile(r"(?<![\w$./-])(echo|printf)(?=[ \t])")
GREP_HEAD = re.compile(r"&?(?:[ \t]|\\?\n)*(?=(?:\w+=\S*[ \t]+|command[ \t]+)*(?:[\w./-]*/)?[ef]?grep[ \t])")
AWK_HEAD = re.compile(r"&?(?:[ \t]|\\?\n)*(?:\w+=\S*[ \t]+|command[ \t]+)*(?:[\w./-]*/)?[gmn]?awk(?=[ \t])")
# Anything piped into tar: tar stops at the end marker while the writer still writes the padding
# behind it (ASK-7854: 14 of 1600 complete `git archive | tar` exports read as failed). The
# cure is a file: `git archive -o F`, `tar -cf F`, then `tar -xf F`.
INTO_TAR = re.compile(r"(?<!\|)\|&?(?:[ \t]|\\?\n)*(?:command[ \t]+)?(?:[\w./-]*/)?(?:bsd|g)?tar(?=[ \t])")
PIPEFAIL = re.compile(r"^(?:[^#\n]*(?:[;&|{]|\bthen\b|\bdo\b))?[ \t]*(?:set|shopt)\b[^#\n]*\bpipefail\b", re.M)
SOURCE_CMD = re.compile(r"(?:^|[;&|{(!]|\b(?:then|do|if|else)\b)[ \t]*(?:source|\.)[ \t]+"
                        r"((?:\$\((?:[^()\n]|\([^()\n]*\))*\)|[^\s;&|)])+)", re.M)


def shell_files(root):
    out = subprocess.run(["git", "-C", root, "ls-files", "-z"], capture_output=True,
                         text=True, check=True).stdout.split("\0")
    found = {}
    for rel in filter(None, out):
        path = os.path.join(root, rel)
        is_sh = rel.endswith(".sh")
        if not is_sh and "." in os.path.basename(rel):
            continue
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        except (OSError, UnicodeDecodeError):
            continue
        first = text.split("\n", 1)[0]
        if is_sh or (first.startswith("#!") and re.search(r"\b(ba)?sh\b", first)):
            found[rel] = text
    return found


def under_pipefail(files):
    """Files that set pipefail, plus every library one of them sources, transitively."""
    covered = {rel for rel, text in files.items() if PIPEFAIL.search(text)}
    by_name = {}
    for rel in files:
        by_name.setdefault(os.path.basename(rel), []).append(rel)
    queue = list(covered)
    while queue:
        text = files[queue.pop()]
        targets = []
        for target in SOURCE_CMD.findall(text):
            targets.append(target.strip("\"'"))
            var = re.fullmatch(r"\"?\$\{?(\w+)\}?\"?", target)
            if var:  # source "$LIB": read what LIB was assigned
                targets += re.findall(r"\b%s=[^\n]*?([\w.-]+\.sh)" % var.group(1), text)
        for target in targets:
            for rel in by_name.get(os.path.basename(target.rstrip('"}')), []):
                if rel not in covered:
                    covered.add(rel)
                    queue.append(rel)
    return covered


def scan(text, pos):
    """Index of the first character at or after pos that ends a simple command.

    Quote and $( ) aware, so `echo "a|b" | grep` ends at the real pipe.
    """
    quote, depth, i, n = "", 0, pos, len(text)
    while i < n:
        c = text[i]
        if c == "\\" and quote != "'":
            if not quote and not depth and text[i + 1:i + 2] == "\n":
                i += 2
                continue
            i += 2
            continue
        if quote == "'":
            quote = "" if c == "'" else quote
        elif c == "$" and text[i + 1:i + 2] == "(":
            end = scan_group(text, i + 2)
            i = end
            continue
        elif quote == '"':
            quote = "" if c == '"' else quote
        elif c in "'\"":
            quote = c
        elif c == "`":
            return i
        elif c in "|;\n)":
            return i
        elif c == "&" and text[i - 1:i] not in (">", "<") and text[i + 1:i + 2] != ">":
            return i
        elif c == "#" and text[i - 1:i] in (" ", "\t"):
            return i
        i += 1
    return n


def scan_group(text, pos):
    """pos is just inside `$(`; return the index after its closing paren."""
    depth, quote, i = 1, "", pos
    while i < len(text) and depth:
        c = text[i]
        if c == "\\" and quote != "'":
            i += 2
            continue
        if quote:
            if c == quote:
                quote = ""
            elif quote == '"' and c == "$" and text[i + 1:i + 2] == "(":
                i = scan_group(text, i + 2)
                continue
        elif c in "'\"":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        i += 1
    return i


def place(prefix):
    """Where this line prefix ends: "'" in a '...' string, "#" in a comment, else "".
    Quoting restarts in $( )."""
    stack, i = [""], 0
    while i < len(prefix):
        c, top = prefix[i], stack[-1]
        if c == "\\" and top != "'":
            i += 2
            continue
        if top == "'":
            if c == "'":
                stack.pop()
        elif c == "$" and prefix[i + 1:i + 2] == "(":
            stack.append("")
            i += 1
        elif c == '"':
            if top == '"':
                stack.pop()
            else:
                stack.append('"')
        elif top == "" and c == "'":
            stack.append("'")
        elif top == "" and c == "#" and prefix[i - 1:i] in ("", " ", "\t", ";"):
            return "#"
        elif top == "" and c == ")" and len(stack) > 1:
            stack.pop()
        i += 1
    return "'" if stack[-1] == "'" else ""


def words(segment):
    return re.findall(r"""(?:"(?:\\.|\$\((?:[^()]|\([^()]*\))*\)|[^"\\])*"|'[^']*'|\\.|[^\s"'\\])+""",
                      segment)


def grep_args(segment):
    """The words after the grep itself, past any `VAR=x` or `command` before it."""
    parts = words(segment)
    for index, word in enumerate(parts):
        if re.fullmatch(r"(?:.*/)?[ef]?grep", word):
            return parts[index + 1:]
    return []


def quiet(args):
    for arg in args:
        if arg == "--":
            break
        if arg in ("--quiet", "--silent"):
            return True
        if re.fullmatch(r"-(?:(?![efmABC])[A-Za-z])*q[A-Za-z]*\d*", arg):
            return True
    return False


def stops_at_count(args):
    """`grep -m 1` leaves at its Nth match, as -q leaves at its first."""
    for arg in args:
        if arg == "--":
            break
        if arg.startswith("--max-count") or re.fullmatch(r"-(?:(?![efABC])[A-Za-z])*m\d*", arg):
            return True
    return False


def awk_exits_early(segment):
    """True when the awk program has an `exit` that is not inside END { ... }, which has read it all."""
    for word in words(segment):
        program = re.sub(r"#[^\n]*", "", word)
        for found in re.finditer(r"\bexit\b", program):
            # Only `END {` opens that block: a pattern such as /DIFF_END/ does not.
            block = re.split(r"\bEND\s*(?=\{)", program[:found.start()])
            if len(block) == 1 or block[-1].count("{") <= block[-1].count("}"):
                return True
    return False


def awk_hits(text):
    """Yield the writer's index for each `echo|printf ... | awk '... exit ...'`."""
    for match in WRITER.finditer(text):
        line_start = text.rfind("\n", 0, match.start()) + 1
        if place(text[line_start:match.start()]):
            continue
        pipe = scan(text, match.end())
        if text[pipe:pipe + 1] != "|" or text[pipe + 1:pipe + 2] == "|":
            continue
        head = AWK_HEAD.match(text, pipe + 1)
        if head and awk_exits_early(text[head.end():scan(text, head.end())]):
            yield match.start()


def hits(text):
    """Yield (writer_start, pipe_index, grep_start, grep_end) for each racy pipeline."""
    for match in WRITER.finditer(text):
        line_start = text.rfind("\n", 0, match.start()) + 1
        where = place(text[line_start:match.start()])
        if where == "#":
            continue
        pipe = scan(text, match.end())
        if text[pipe:pipe + 1] != "|" or text[pipe + 1:pipe + 2] == "|":
            continue
        # A writer that starts inside a quoted string (`bash -c 'echo "$X"' ...`)
        # reads the closing quote as an opening one and runs on to a later line's
        # pipe. A writer argument that really spans lines is not looked at.
        if re.search(r"(?<!\\)\n", text[match.start():pipe]):
            continue
        # `|&`, `LC_ALL=C grep`, `command grep` and `/usr/bin/grep` race the same way.
        head = GREP_HEAD.match(text, pipe + 1)
        if not head:
            continue
        # `check '... | grep -q x'`: the closing quote of the eval string ends the
        # grep. Reading it as an opening quote put a here-string into the NEXT word.
        stop = len(text)
        if where == "'":
            stop = text.find("'", head.end())
            stop = len(text) if stop < 0 else stop
        end = scan(text[:stop], head.end())
        args = grep_args(text[head.end():end])
        if quiet(args) or stops_at_count(args):
            yield match.start(), pipe, head.end(), end


def tar_hits(text):
    """Yield the index of each pipe whose reader is tar, comments and quoted text left out."""
    for match in INTO_TAR.finditer(text):
        line_start = text.rfind("\n", 0, match.start()) + 1
        if not place(text[line_start:match.start()]):
            yield match.start()


def line_of(text, index):
    start = text.rfind("\n", 0, index) + 1
    end = text.find("\n", index)
    return text[start:len(text) if end < 0 else end].strip()


def count_lines(text):
    counts = {}
    for writer in [hit[0] for hit in hits(text)] + list(awk_hits(text)) + list(tar_hits(text)):
        key = line_of(text, writer)
        counts[key] = counts.get(key, 0) + 1
    return counts


def current(root):
    files = shell_files(root)
    found = {rel: count_lines(files[rel]) for rel in sorted(under_pipefail(files))}
    return {rel: lines for rel, lines in found.items() if lines}


def show(root, ref, rel):
    """The file's text at ref, or None when it was not there."""
    got = subprocess.run(["git", "-C", root, "show", f"{ref}:{rel}"], capture_output=True,
                         text=True, errors="replace")
    return got.stdout if got.returncode == 0 else None


def here_string(writer, args_of_grep):
    """The word to feed grep, or None when a rewrite could change what it means."""
    parts = words(writer)
    if not parts:
        return None
    command, args = parts[0], parts[1:]
    newline_added = False
    if command == "echo" and len(args) == 1:
        word = args[0]
    elif command == "printf" and len(args) == 2 and args[0] in ("'%s'", '"%s"', "'%s\\n'", '"%s\\n"'):
        word = args[1]
        newline_added = "\\n" not in args[0]
    else:
        return None
    # One double-quoted word only: unquoted would word-split differently, and
    # "$@" / "${a[@]}" are many words that <<< would join into one line.
    if not (word.startswith('"') and word.endswith('"')) or "$@" in word or "[@]" in word:
        return None
    if newline_added:
        # printf '%s' on an empty value feeds NO line; <<< feeds one empty line.
        # Only a pattern that can match an empty line can tell the difference.
        flags = "".join(a[1:] for a in args_of_grep if re.fullmatch(r"-[A-Za-z]+", a))
        operands = [a for a in args_of_grep if not a.startswith("-")]
        pattern = operands[0].strip("\"'") if operands else ""
        if "v" in flags or re.fullmatch(r"\^?(\[[^]]*\]\*|\.\*|\\s\*)?\$?", pattern):
            return None
    return word


def fix_text(text):
    edits = []
    for writer, pipe, grep, end in hits(text):
        word = here_string(text[writer:pipe].strip(), grep_args(text[grep:end]))
        if word is None:
            continue
        stop = grep + len(text[grep:end].rstrip().rstrip("\\").rstrip())
        redirect = re.search(r"[ \t]\d*[<>&]*[<>].*$", text[grep:stop])
        if redirect and redirect.group(0).count("'") % 2 == 0 and redirect.group(0).count('"') % 2 == 0:
            stop = grep + redirect.start()
        edits.append((writer, stop, text[grep:stop] + " <<<" + word))
    for start, stop, new in reversed(edits):
        text = text[:start] + new + text[stop:]
    return text, len(edits)


def load(raw):
    data = json.loads(raw)
    return data["allowed"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--repo-root", default=".")
    parser.add_argument("--base")
    parser.add_argument("--fix", action="store_true")
    parser.add_argument("--skip")
    parser.add_argument("--write-baseline", action="store_true")
    args = parser.parse_args(argv)
    root = os.path.abspath(args.repo_root)
    path = os.path.join(root, BASELINE)

    if args.fix:
        skip = set()
        if args.skip:
            with open(args.skip, encoding="utf-8") as handle:
                skip = {line.strip() for line in handle if line.strip()}
        files = shell_files(root)
        total = 0
        for rel in sorted(under_pipefail(files) - skip):
            new, count = fix_text(files[rel])
            if count:
                with open(os.path.join(root, rel), "w", encoding="utf-8") as handle:
                    handle.write(new)
                print(f"{count:4d} {rel}")
                total += count
        print(f"rewrote {total} pipeline(s)")
        return 0

    found = current(root)
    if args.write_baseline:
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"why": "ASK-7854: lines still piping into grep -q under pipefail. "
                              "This list only shrinks.", "allowed": found},
                      handle, indent=1, sort_keys=True)
            handle.write("\n")
        print(f"baseline: {sum(sum(v.values()) for v in found.values())} line(s)")
        return 0

    try:
        with open(path, encoding="utf-8") as handle:
            allowed = load(handle.read())
    except FileNotFoundError:
        allowed = {}

    failures = []
    if args.base:
        known = subprocess.run(["git", "-C", root, "rev-parse", "--verify", "-q",
                                f"{args.base}^{{commit}}"], capture_output=True)
        if known.returncode != 0:
            print(f"pipefail-grep-lint: cannot resolve --base {args.base}; refusing", file=sys.stderr)
            return 2
        old = show(root, args.base, BASELINE)
        if old is not None:  # absent at base: this change introduces the baseline
            before = load(old)
            for rel, lines in allowed.items():
                for line, count in lines.items():
                    if count > before.get(rel, {}).get(line, 0):
                        failures.append(f"{rel}: the baseline grew (it may only shrink): {line}")
            # A line fixed on main without shrinking the baseline leaves a free slot.
            # Counting the file at the base keeps that slot from letting the line back in.
            for rel, lines in found.items():
                then = count_lines(show(root, args.base, rel) or "")
                for line, count in lines.items():
                    if then.get(line, 0) < count <= allowed.get(rel, {}).get(line, 0):
                        failures.append(f"{rel}: new since {args.base}, the baseline does not cover it: {line}")
    for rel, lines in found.items():
        for line, count in lines.items():
            if count > allowed.get(rel, {}).get(line, 0):
                failures.append(f"{rel}: {line}")

    if failures:
        print("pipefail-grep-lint: a true match can read as 'not found' here (ASK-7854).\n"
              "Use a here-string: grep -q PATTERN <<<\"$VAR\", awk '... exit' <<<\"$VAR\". For a pipe into tar use a file: "
              "git archive -o F, then tar -xf F.", file=sys.stderr)
        for failure in failures:
            print("  " + failure, file=sys.stderr)
        return 1
    left = sum(sum(v.values()) for v in found.values())
    spare = sum(sum(v.values()) for v in allowed.values()) - left
    print(f"pipefail-grep-lint: ok, no new line ({left} baselined)"
          + (f"; {spare} baseline entries are fixed, run --write-baseline" if spare else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
