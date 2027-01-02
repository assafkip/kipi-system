#!/usr/bin/env python3
"""Install the reviewed OpenCode fence and report drift from it.

The fence lived only on one machine, so nobody could tell whether the installed
copy was the reviewed one. This script ties the installed plugin to this copy.

Exit codes: 0 means installed or identical, 1 means drift or not installed,
and 2 means a usage, read, or write failure.
"""

import argparse
import hashlib
import os
import shutil
import sys
import tempfile

NAME = "claude-hook-bridge.ts"


def sha256(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="compare without writing anything")
    parser.add_argument("--replace", action="store_true",
                        help="overwrite a different installed copy")
    parser.add_argument("--dest", default=os.path.expanduser(
        "~/.config/opencode/plugin"), help="plugin folder (default: %(default)s)")
    args = parser.parse_args(argv)
    if args.check and args.replace:
        parser.error("--check and --replace cannot be used together")
    return args


def write_atomically(source, target, folder):
    os.makedirs(folder, exist_ok=True)
    # OpenCode loads every .ts file in the plugin folder, so a leftover
    # temporary must not end in .ts or it would run as a second plugin.
    fd, temporary = tempfile.mkstemp(prefix=".claude-hook-bridge-",
                                     suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "wb") as output, open(source, "rb") as source_file:
            shutil.copyfileobj(source_file, output)
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)
    except BaseException:
        try: os.unlink(temporary)
        except FileNotFoundError: pass
        raise


def main(argv=None):
    args = parse_args(argv)
    source = os.path.join(os.path.dirname(os.path.abspath(__file__)), NAME)
    folder = os.path.abspath(args.dest)
    target = os.path.join(folder, NAME)

    try:
        repository_hash = sha256(source)
    except OSError as error:
        print(f"error reading repository {source}: {error}", file=sys.stderr)
        return 2

    try:
        installed_hash = sha256(target)
    except FileNotFoundError:
        installed_hash = None
    except OSError as error:
        print(f"error reading installed {target}: {error}", file=sys.stderr)
        return 2

    if args.check:
        if installed_hash is None: print(f"not installed: {target}"); return 1
        if installed_hash == repository_hash:
            print(f"same sha256: {repository_hash}")
            return 0
        print(f"repository sha256: {repository_hash}\n"
              f"installed sha256: {installed_hash}")
        return 1

    if installed_hash is not None and installed_hash != repository_hash:
        if not args.replace:
            # The live copy was edited in place for months, so an overwrite could
            # destroy a change that was never copied back.
            print(f"repository sha256: {repository_hash}\n"
                  f"installed sha256: {installed_hash}")
            print("--replace overwrites the installed copy")
            return 1
    elif installed_hash == repository_hash:
        print(f"already the same sha256: {repository_hash}")
        return 0

    try:
        write_atomically(source, target, folder)
        installed_hash = sha256(target)
    except OSError as error:
        print(f"error installing {target}: {error}", file=sys.stderr)
        return 2

    if installed_hash != repository_hash:
        print(f"error: installed {installed_hash} != repository {repository_hash}",
              file=sys.stderr)
        return 2
    print(f"installed {target} sha256: {installed_hash}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
