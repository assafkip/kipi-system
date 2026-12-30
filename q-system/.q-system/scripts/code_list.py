#!/usr/bin/env python3
"""List repository functions that say what they do, without using a model (ASK-3829)."""
import argparse
import ast
import io
import itertools
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
FUNCTION_NODES = (ast.FunctionDef, ast.AsyncFunctionDef)
EXCLUDED_PATHS = re.compile(r"(^|/)tests?/|(^|/)test[_-]|fixtures|(^|/)output/")


def clean(text, limit=None):
    """Collapse whitespace, optionally keeping only a shortened first paragraph."""
    if not text:
        return ""
    if limit is not None:
        text = text.split("\n\n", 1)[0]
    return re.sub(r"\s+", " ", text).strip()[:limit]


def remaining(deadline):
    return max(0, deadline - time.monotonic())


def read_files(repo, ref, seconds):
    """Read included source files at a Git ref with two commands and one deadline."""
    deadline = time.monotonic() + seconds
    command = ["git", "-C", repo, "ls-tree", "-r", "-z", ref]
    raw_tree = subprocess.run(command, capture_output=True, timeout=remaining(deadline), check=True).stdout
    entries = []
    for record in raw_tree.split(b"\0")[:-1]:
        metadata, raw_path = record.split(b"\t", 1)
        unused_mode, kind, blob_id = metadata.split()
        path = os.fsdecode(raw_path)
        included = kind == b"blob" and path.endswith((".py", ".sh"))
        if included and not EXCLUDED_PATHS.search(path):
            entries.append((path, blob_id))
    request = b"".join(blob_id + b"\n" for unused_path, blob_id in entries)
    batch = subprocess.run(["git", "-C", repo, "cat-file", "--batch"], capture_output=True, input=request,
                           timeout=remaining(deadline), check=True).stdout
    stream = io.BytesIO(batch)
    files = {}
    for path, unused_blob_id in entries:
        size = int(stream.readline().rsplit(b" ", 1)[1])
        contents = stream.read(size)
        stream.read(1)
        files[path] = contents.decode(errors="replace")
    return files


def _comment_start(lines, start):
    while start and lines[start - 1].lstrip().startswith("#") and not lines[start - 1].startswith("#!"):
        start -= 1
    return start


def _shell_name(line):
    pattern = r"^\s*(?:function\s+([A-Za-z_]\w*)|([A-Za-z_]\w*)\s*\(\s*\))\s*\{"
    match = re.match(pattern, line)
    return (match.group(1) or match.group(2)) if match else None


def _describe_python(text):
    """Describe a Python file and its documented functions, or reject bad syntax."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    functions = {}
    for node in ast.walk(tree):
        if isinstance(node, FUNCTION_NODES) and ast.get_docstring(node):
            functions.setdefault(node.name, clean(ast.get_docstring(node), 90))
    return clean(ast.get_docstring(tree), 160), functions


def _describe_shell(text):
    lines = text.splitlines()
    functions = {}
    top = [line.strip() for line in lines[:20] if not line.startswith("#!")]
    header = itertools.takewhile(lambda line: line[:1] == "#", itertools.dropwhile(lambda line: line[:1] != "#", top))
    for index, line in enumerate(lines):
        name = _shell_name(line)
        if not name:
            continue
        start = _comment_start(lines, index)
        comments_above = [line.lstrip()[1:].strip() for line in lines[start:index]]
        same_line = line.split("#", 1)[1] if "#" in line else ""
        documentation = clean("\n".join(comments_above) or same_line, 90)
        if documentation:
            functions.setdefault(name, documentation)
    return clean("\n".join(line[1:].strip() for line in header), 160), functions


def describe_files(files):
    """Describe parseable files, sorted by path, leaving out broken Python files."""
    described = {}
    for path in sorted(files):
        description = _describe_python(files[path]) if path.endswith(".py") else _describe_shell(files[path])
        if description is not None:
            described[path] = description
    return described


def format_list(described):
    rows = []
    for path, (file_doc, functions) in described.items():
        rows.append(f"{path}: {file_doc}")
        rows.extend(f"  {name}: {documentation}" for name, documentation in functions.items())
    return "\n".join(rows)


def snippet(path, function, text):
    """Return numbered source lines with decorators and comments above a function."""
    lines = text.splitlines()
    if not function:
        start = 0
        end = min(200, len(lines))
    elif path.endswith(".py"):
        nodes = [node for node in ast.walk(ast.parse(text))
                 if isinstance(node, FUNCTION_NODES) and node.name == function and ast.get_docstring(node)]
        if not nodes:
            raise ValueError(f"unknown function: {function}")
        node = nodes[0]
        start = min([node.lineno] + [item.lineno for item in node.decorator_list]) - 1
        end = node.end_lineno
    else:
        starts = [index for index, line in enumerate(lines) if _shell_name(line) == function]
        if not starts:
            raise ValueError(f"unknown function: {function}")
        start = starts[0]
        end = len(lines)
    start = _comment_start(lines, start)
    return "\n".join(f"{index + 1}: {lines[index]}" for index in range(start, min(end, start + 260)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=str(HERE.parents[2]))
    parser.add_argument("--ref", default="origin/main")
    parser.add_argument("--seconds", type=int, default=60)
    args = parser.parse_args(argv)
    try:
        files = read_files(args.repo, args.ref, args.seconds)
    except subprocess.TimeoutExpired:
        print(f"no list in {args.seconds} seconds", file=sys.stderr)
        return 75
    except subprocess.CalledProcessError as error:
        print(f"no list: {error.stderr.decode(errors='replace').strip()}", file=sys.stderr)
        return 75
    print(format_list(describe_files(files)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
