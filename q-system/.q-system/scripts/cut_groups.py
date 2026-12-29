#!/usr/bin/env python3
"""Which files of a too big change go into one part, and in which order the parts land (ASK-3829).

Used by cut-change.py, which reads the files from git and counts them with change-size.py. Here is
no git and no disk. A file is never split: a script cannot know which of its lines work alone, so a
file, or a file with its own test, over the limit comes back as a part over the limit, and the
caller names it as one that needs a hand cut.
"""
from __future__ import annotations   # launchd jobs run python 3.9

import re
from collections import Counter
from os.path import commonprefix
from pathlib import Path

# A separate part costs an order, a review and a merge. Under this many lines it goes into the
# shared last part. Seen on a real change: 11 parts, 5 of them under 3 lines.
SMALL = 20


def mentions(text):
    """How often each name is used. A bare word ("jobs") counts only where it is imported."""
    found = Counter()
    for line in text.splitlines():
        for token in re.findall(r"[\w-]+(?:\.[\w-]+)*", line):
            for word in {token, *token.split(".")}:
                if "import " in line or re.search(r"[._-]", word):
                    found[word.replace("-", "_")] += 1
    return found


def stem(path):
    return Path(path).stem.replace("-", "_")


def _uses(texts):
    """{file: {changed file it names: how often}}, by file name, or by module name for python.

    A comment that talks about a script does not need it, so whole-line comments of code are left
    out, as change-size.py does it. A docstring counts: too many links is the safe side."""
    uses = {f: {} for f in texts}
    for f, text in texts.items():
        if f.endswith((".py", ".sh")):
            text = "\n".join(x for x in text.splitlines() if not x.lstrip().startswith("#"))
        words = mentions(text)
        # Of two files with one name, the one that stands nearest to f is meant.
        nearest = {Path(g).name: g for g in sorted(texts, key=lambda g: (len(commonprefix([f, g])), g))}
        for g in nearest.values():
            n = words[Path(g).name.replace("-", "_")]
            if g.endswith(".py") and stem(g) != "__init__":
                n += words[stem(g)]
            if n and g != f:
                uses[f][g] = n
    return uses


def _order(files, uses, unit, join):
    """(the units, what is needed comes first; {unit: the units it needs}). A cycle becomes one unit."""
    def graph():
        needs = {u: set() for u in unit.values()}
        for f in files:
            needs[unit[f]] |= {unit[g] for g in uses[f]} - {unit[f]}
        return needs

    needs, order = graph(), []
    while len(order) < len(needs):
        left = needs.keys() - set(order)
        free = [u for u in left if not needs[u] & left]
        if free:
            order.append(min(free))
            continue
        path = [min(left)]   # none is free, so this walk has to meet itself
        while (step := min(needs[path[-1]] & left)) not in path:
            path.append(step)
        for u in path[path.index(step):]:
            join(step, u)
        needs = graph()
    return order, needs


def group(lines, texts, renames, limit, is_test, is_code):
    """[(files, numbers of the parts that land before it)], in landing order, numbered from 1.

    lines: {file: counted lines}, texts: {file: what may name other files}, renames: [(old, new)],
    is_test and is_code: {file: bool}, where a test is not code.
    """
    files, uses, unit = sorted(texts), _uses(texts), {f: f for f in texts}
    for f in files:
        if is_code[f]:   # code runs without its test, so the test may land after it
            uses[f] = {g: n for g, n in uses[f].items() if not is_test[g]}

    def join(a, b):
        old, new = unit[b], unit[a]
        unit.update({f: new for f in files if unit[f] == old})

    # What is not code lands with the code it is about: first the test named after it, whatever the
    # size, for no code lands untested. A further test or a text joins only while there is room, or
    # it lands after the code: it must not make a part too big that could have been cut.
    # What a test uses goes before what its name looks like.
    code = [g for g in files if is_code[g]]
    own = {f: [g for g in code if is_test[f] and stem(g) in stem(f) and (g in uses[f] or not uses[f])] for f in files}
    # Code that has to land as one is joined first, or the room for a text is counted too large.
    _order(code, {f: {g: n for g, n in uses[f].items() if is_code[g]} for f in code}, unit, join)
    proves = {f for f in files if is_test[f] and lines.get(f)}   # a test that is only deleted proves nothing
    has_test = set()
    for f in sorted((f for f in files if not is_code[f]), key=lambda f: (not own[f], f not in proves, lines.get(f, 0))):
        near = (own[f] or [g for g in uses[f] if not (is_test[f] and is_test[g])]
                or [g for g in files if f in uses[g]])
        if not near:
            continue
        best = max(near, key=lambda g: (uses[f].get(g, 0), len(stem(g)), g))
        together = sum(lines.get(g, 0) for g in files if unit[g] in (unit[f], unit[best]))
        if together < limit or (f in proves and is_code[best] and best not in has_test):
            join(best, f)
            has_test.update({best} if f in proves else ())
    for old, new in renames:
        join(old, new)
    order, needs = _order(files, uses, unit, join)

    family = {u: u for u in order}   # units that need each other, straight or through a third
    for u in order:
        for other in needs[u]:
            old, new = family[other], family[u]
            family = {k: new if v == old else v for k, v in family.items()}
    size = Counter()
    for f in files:
        size[family[unit[f]]] += lines.get(f, 0)
    covered = {unit[f] for f in proves}   # a test here, or of what uses this
    for u in reversed(order):
        covered |= needs[u] if u in covered else set()
    own_part = {u: u in covered and size[family[u]] >= SMALL for u in order}
    order.sort(key=lambda u: not own_part[u])   # small things and untested code share the last parts

    parts, current, place = [], {}, {}
    for u in order:
        members, key = [f for f in files if unit[f] == u], family[u] if own_part[u] else None
        if key not in current or sum(lines.get(f, 0) for f in members + parts[current[key]][0]) >= limit:
            current[key] = len(parts)
            parts.append(([], set()))
        n = place[u] = current[key]
        parts[n][0].extend(members)
        parts[n][1].update({place[v] + 1 for v in needs[u]} - {n + 1})
        if u not in covered and any(is_code[f] for f in members):
            parts[n][1].update(range(1, n + 1))   # no test would say that it came too early
    return [(own, sorted(after)) for own, after in parts]
