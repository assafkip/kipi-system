#!/usr/bin/env python3
"""hook_pin: run skeleton-owned hooks from the pinned kipi-system copy (ASK-7106).

Why this exists. An instance's hooks ran `$CLAUDE_PROJECT_DIR/q-system/.q-system/
scripts/<gate>`, a per-instance copy that only kipi-update.sh refreshes, and every
consulting sync waits on a founder approval. Merged gate fixes sat unused for hours.
The pinned copy (~/.local/state/kipi/dispatch/kipi-system) tracks origin/main.

The pinned form of a hook command is the old command with ONE change: the instance
path token becomes "$KIPI_HOOK", and a prefix sets KIPI_HOOK to the pinned path,
falling back to the old token when the pinned file is missing:

    KIPI_HOOK="<pinned>/<name>"; [ -f "$KIPI_HOOK" ] || KIPI_HOOK=<old token>; <old command>

The transform is exactly invertible (unpin(repin(c)) == c). That is load-bearing:
apply_claude_changes.py's hook census keys on the exact command string and refuses
any member that disappears. It reads unpin(command), so a repin is the same member
and a real removal is still a removal.

The ONE reader of pinned-hooks.json. CLI: `hook_pin.py check <settings.json>...`
exits 1 and names every hook that wires a listed script through an instance path.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REGISTRY = os.path.join(HERE, "..", "pinned-hooks.json")
SCRIPTS_REL = "q-system/.q-system/scripts/"
VAR = "KIPI_HOOK"
# An exit 2 on a Stop hook keeps the turn open, and a missing file never comes back
# by itself, so the fail-closed segment is never written on these events.
NO_FAIL_CLOSED_EVENTS = ("Stop", "SubagentStop")


class PinError(ValueError):
    """A command this module refuses to rewrite. The message says why."""


def load_registry(path=None):
    with open(path or REGISTRY) as fh:
        reg = json.load(fh)
    if not isinstance(reg.get("scripts"), dict) or not reg.get("pinned_root"):
        raise PinError("pinned-hooks.json needs pinned_root and a scripts object")
    return reg


def pinned_path(reg, name):
    return "%s/%s%s" % (reg["pinned_root"], SCRIPTS_REL, name)


def _token_re(name):
    """An instance spelling of <name>: a path ending in q-system/.q-system/scripts/<name>,
    either a whole double-quoted word or a bare word. A path inside a longer quoted
    string (an echo message) is neither, so it is never rewritten: swapping in
    "$KIPI_HOOK" there would break the quoting."""
    tail = re.escape(SCRIPTS_REL + name)
    path = r"[^\s\"';|&()<>]*/" + tail
    return re.compile(
        r'(?<![^\s;|&(])("' + path + r'"|' + path + r')(?![^\s;|&)])')


def _prefix_re():
    return re.compile(
        r'\A' + VAR + r'="(?P<pin>[^"]+/' + re.escape(SCRIPTS_REL) + r'(?P<name>[A-Za-z0-9_.\-]+))"; '
        r'\[ -f "\$' + VAR + r'" \] \|\| ' + VAR + r'=(?P<tok>"[^"]*"|[^\s;]+); '
        r'(?P<gate>\[ -f "\$' + VAR + r'" \] \|\| \{ echo "[^"]*" >&2; exit 2; \}; )?'
        r'(?P<body>.*)\Z', re.S)


def _gate_segment(name):
    return ('[ -f "$%s" ] || { echo "%s: no pinned or instance copy, the gate cannot run '
            '(ASK-7106)" >&2; exit 2; }; ' % (VAR, name))


def parse_pinned(command):
    """The match of a pinned command, or None."""
    return _prefix_re().match(command or "")


def unpin(command):
    """The instance form a pinned command was made from; any other command unchanged."""
    m = parse_pinned(command)
    if not m:
        return command
    body = m.group("body")
    if body.count("$" + VAR) != body.count('"$%s"' % VAR):
        return command
    return body.replace('"$%s"' % VAR, m.group("tok"))


def instance_tokens(command, name, reg):
    """The distinct instance-path spellings of <name> in an unpinned command."""
    pin = pinned_path(reg, name)
    found = []
    for m in _token_re(name).finditer(command):
        tok = m.group(1)
        if tok.strip('"') == pin or "/dispatch/kipi-system/" in tok:
            continue
        if tok not in found:
            found.append(tok)
    return found


def repin(command, name, reg, event=""):
    """The pinned form of command. Already-pinned input comes back unchanged."""
    if parse_pinned(command):
        return command
    if VAR in command:
        raise PinError("%s already appears in the command, so the rewrite would not invert" % VAR)
    toks = instance_tokens(command, name, reg)
    if not toks:
        raise PinError("no instance path to %s in the command" % name)
    if len(toks) > 1:
        raise PinError("%s is spelled %d ways in one command: %s" % (name, len(toks), ", ".join(toks)))
    tok = toks[0]
    body = command.replace(tok, '"$%s"' % VAR)
    out = '%s="%s"; [ -f "$%s" ] || %s=%s; ' % (VAR, pinned_path(reg, name), VAR, VAR, tok)
    if reg["scripts"].get(name, {}).get("gate") and event not in NO_FAIL_CLOSED_EVENTS:
        out += _gate_segment(name)
    out += body
    if unpin(out) != command:  # the census contract; never ship a form that does not invert
        raise PinError("rewrite of %s does not invert" % name)
    return out


def iter_hooks(settings):
    """(event, matcher, command) for every command hook in a settings object."""
    for event, groups in (settings.get("hooks") or {}).items():
        if not isinstance(groups, list):
            continue
        for group in groups:
            if not isinstance(group, dict):
                continue
            for hook in group.get("hooks") or []:
                if isinstance(hook, dict) and isinstance(hook.get("command"), str):
                    yield event, group.get("matcher", ""), hook["command"]


def unpinned(settings, reg):
    """[(event, matcher, name, command)] for each hook that runs a listed script from an
    instance copy without the pinned path, or pins a gate without its fail-closed exit."""
    bad = []
    for event, matcher, command in iter_hooks(settings):
        m = parse_pinned(command)
        if m:
            name = m.group("name")
            spec = reg["scripts"].get(name)
            want_gate = bool(spec and spec.get("gate")) and event not in NO_FAIL_CLOSED_EVENTS
            if m.group("pin") != pinned_path(reg, name) or (want_gate and not m.group("gate")):
                bad.append((event, matcher, name, command))
            continue
        for name in reg["scripts"]:
            if instance_tokens(command, name, reg):
                bad.append((event, matcher, name, command))
    return bad


def repin_text(content, names, reg):
    """Rewrite a settings.json TEXT so every hook running one of names is pinned.

    Text-level, not a json re-dump: the file keeps every other byte, so the diff is
    the hooks and nothing else. Returns (new_content, {name: count rewritten}).
    Raises PinError on an unlisted name, when no hook runs any name, or a command whose
    JSON spelling is not in the file verbatim."""
    for name in names:
        if name not in reg["scripts"]:
            raise PinError("%s is not in pinned-hooks.json scripts" % name)
    try:
        settings = json.loads(content)
    except ValueError as exc:
        raise PinError("settings is not valid JSON: %s" % exc)
    changes, counts, seen = {}, {n: 0 for n in names}, {n: 0 for n in names}
    for event, _matcher, command in iter_hooks(settings):
        current = unpin(command)
        for name in names:
            if parse_pinned(command) and parse_pinned(command).group("name") == name:
                seen[name] += 1
                want = repin(current, name, reg, event)
                if want != command:
                    _record(changes, command, want)
                    counts[name] += 1
            elif instance_tokens(command, name, reg) and not parse_pinned(command):
                seen[name] += 1
                _record(changes, command, repin(command, name, reg, event))
                counts[name] += 1
    # One proposal serves every instance and the user root, and each wires a subset,
    # so an absent name is fine. None at all means the proposal hit the wrong file.
    if not any(seen.values()):
        raise PinError("no hook runs any of %s" % ", ".join(names))
    for old, new in changes.items():
        old_s, new_s = json.dumps(old), json.dumps(new)
        if old_s not in content:
            raise PinError("command not found verbatim as JSON text: %s" % old[:80])
        content = content.replace(old_s, new_s)
    return content, counts


def unpin_text(content, names, reg):
    """The inverse of repin_text, for a script moved OUT of the pinned list (to
    per_instance). Every hook pinned to one of names goes back to its instance form.
    Refuses a name still listed in scripts: the check would only go red again.
    Returns (new_content, {name: count restored})."""
    for name in names:
        if name in reg["scripts"]:
            raise PinError("%s is still in pinned-hooks.json scripts; move it to per_instance first" % name)
    try:
        settings = json.loads(content)
    except ValueError as exc:
        raise PinError("settings is not valid JSON: %s" % exc)
    # Collected first, replaced once: one command wired on two matchers is one text
    # spelling, and replacing inside the loop found it gone on the second visit
    # (PR #1224 review r2, minor).
    counts, changes = {n: 0 for n in names}, {}
    for _event, _matcher, command in iter_hooks(settings):
        m = parse_pinned(command)
        if not m or m.group("name") not in counts:
            continue
        changes[command] = unpin(command)
        counts[m.group("name")] += 1
    for old, new in changes.items():
        old_s = json.dumps(old)
        if old_s not in content:
            raise PinError("command not found verbatim as JSON text: %s" % old[:80])
        content = content.replace(old_s, json.dumps(new))
    return content, counts


def _record(changes, old, new):
    if changes.get(old, new) != new:
        raise PinError("one command needs two pinned forms (two events, gate and not): %s" % old[:80])
    changes[old] = new


def main(argv):
    if len(argv) < 2 or argv[0] != "check":
        print("usage: hook_pin.py check <settings.json>...", file=sys.stderr)
        return 2
    reg = load_registry(os.environ.get("KIPI_PINNED_HOOKS"))
    rc = 0
    for path in argv[1:]:
        with open(path) as fh:
            settings = json.load(fh)
        for event, matcher, name, command in unpinned(settings, reg):
            rc = 1
            print("%s: %s [%s] runs %s without the pinned copy: %s"
                  % (path, event, matcher or "*", name, command[:120]))
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
