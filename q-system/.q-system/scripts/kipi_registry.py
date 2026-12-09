#!/usr/bin/env python3
"""The ONE resolver for the fleet registry (ASK-2860).

NOTE: this stops tracking going forward only. The earlier commits of a public repo
still hold the old file; scrubbing history is a separate founder decision.

WHY THIS EXISTS. instance-registry.json holds client names and local paths and
was tracked in a PUBLIC repo (48 commits). The live copy now lives outside git,
and many readers each computed `<root>/instance-registry.json` themselves. A
worktree, a pinned job checkout and CI have no such file, so each reader would
fail its own way. One order; paths.py (kipi-mcp) mirrors step 3 with its own
ancestor-walk gate, and a few scripts keep extra rungs. Use this module:

  1. $KIPI_REGISTRY                     explicit override (tests, operators)
  2. <root>/instance-registry.json      when it opens (file or symlink): the
                                        operator MAY keep a gitignored symlink
                                        here; nothing creates or requires it
  3. ~/.config/kipi/instance-registry.json   the live copy, only for a tree that
                                        is_skeleton() says is the skeleton

Two different questions, kept apart on purpose:
  resolve(root)      -> where the DATA is (None when nowhere)
  is_skeleton(root)  -> "this tree is the skeleton": the root file OR the
                        tracked instance-registry.example.json. The example
                        carries the marker into worktrees and CI, which have
                        no live file. It must never be mistaken for data.
"""
import os
import sys

NAME = "instance-registry.json"
EXAMPLE = "instance-registry.example.json"


def live_path():
    home = os.environ.get("HOME") or os.path.expanduser("~")
    return os.path.join(home, ".config", "kipi", NAME)


def resolve(root=None):
    env = os.environ.get("KIPI_REGISTRY")
    if env:
        return env
    if root:
        cand = os.path.join(str(root), NAME)
        # exists() and not lexists(): a dangling symlink would hand readers a
        # path that cannot be opened, so it falls through to the live copy.
        if os.path.exists(cand):
            return cand
    # Only a skeleton-marked tree reaches the fleet registry. An instance has no
    # marker. A fixture that CLONES HEAD does carry the example, so it reaches the
    # live file on a machine that has one: a fixture that must be hermetic sets
    # KIPI_REGISTRY or HOME itself.
    if not (root and is_skeleton(root)):
        return None
    live = live_path()
    return live if os.path.exists(live) else None


def is_skeleton(root):
    root = str(root)
    return os.path.lexists(os.path.join(root, NAME)) or \
        os.path.exists(os.path.join(root, EXAMPLE))


if __name__ == "__main__":
    # Shell readers: `python3 kipi_registry.py [root]` prints the path, exit 1 if none.
    p = resolve(sys.argv[1] if len(sys.argv) > 1 else None)
    if not p:
        sys.exit(1)
    print(p)
