#!/usr/bin/env python3
"""storage-move.py: archive approved evidence cases to two places, then let the
founder remove the local untracked copy. (ASK-6171)

Plan: q-system/output/plans/mac-storage-move-2026-12-01.md, items 1 and 3.
Founder rulings 2026-12-01: option 1 "move" for approved classes, and an approved
list of cases from one client engagement; Drive allowed for that evidence (recorded
in the engagement's own decision log).

Why two copies: /Volumes/Storage shares one USB disk with the Time Machine volume
and is itself excluded from Time Machine (measured 2026-12-01, ASK-6164 review).
A single Storage copy would be the only copy once the local files go.

Subcommands:
  archive       copy each case to the Storage archive (plain files, which Miyo
                indexes) and verify a sha256 manifest; build an AES-256 dmg and
                copy it into the Drive folder. Copies only; never removes anything.
                A case is archived once: a second run on the same case refuses.
  mark-drive    record the md5 that Google Drive reports for a case's dmg. It is
                refused unless it equals the local dmg md5.
  plan-removal  print what `remove` would delete: untracked files only, each one
                still byte-identical to its archived copy.
  remove        delete exactly that list. Refuses unless Drive is verified AND it
                runs on an interactive terminal where a person types the case
                names back. Why not ALLOW_DESTRUCTIVE (PR #975 review, major 3):
                destructive-op-deny.sh has no pattern for this script, so an env
                prefix was a gate an agent could satisfy inline. An agent's Bash
                has no TTY on stdin; that is the property this gate reads.

Runs under /usr/bin/python3 (3.9): no 3.10+ syntax.
"""
import argparse
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from contextlib import contextmanager

import fcntl

STATE_DIR = os.path.expanduser("~/.local/state/kipi/storage-move")
KEYCHAIN_SERVICE = "ask-case-archive-dmg"
STUB = "ARCHIVED.md"


def sha256(path, algo="sha256"):
    h = hashlib.new(algo)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def nfc(s):
    # macOS hands os.walk names in whatever form they were created (often NFD),
    # while git reports NFC (core.precomposeunicode). Unnormalised, a byte-identical
    # archived file was "changed or missing" forever (PR #990 review minor).
    return unicodedata.normalize("NFC", s)


def manifest(root):
    """relpath -> sha256 for regular files; symlinks are recorded, never followed.
    Keys are NFC."""
    out = {}
    for d, dirs, files in os.walk(root, followlinks=False):
        for name in files:
            p = os.path.join(d, name)
            rel = nfc(os.path.relpath(p, root))
            if os.path.islink(p):
                out[rel] = "link:" + os.readlink(p)
            elif os.path.isfile(p):
                out[rel] = sha256(p)
        # os.walk lists a symlink to a directory under dirs, not files, while git
        # lists it as a file. Unrecorded, it was a "changed or missing" problem
        # on every run (PR #975 review minor).
        for name in dirs:
            p = os.path.join(d, name)
            if os.path.islink(p):
                out[nfc(os.path.relpath(p, root))] = "link:" + os.readlink(p)
    return out


def load_state(state_dir):
    p = os.path.join(state_dir, "state.json")
    if os.path.exists(p):
        with open(p) as f:
            return json.load(f)
    return {}


def save_state(state_dir, state):
    os.makedirs(state_dir, exist_ok=True)
    p = os.path.join(state_dir, "state.json")
    # Unique temp name: a fixed state.json.tmp let two runs clobber each other.
    fd, tmp = tempfile.mkstemp(dir=state_dir, prefix="state.", suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(state, f, indent=2, sort_keys=True)
    os.replace(tmp, p)


@contextmanager
def state_lock(state_dir):
    """Hold an exclusive lock across load_state -> change -> save_state. Two runs
    each saving their own read of state.json dropped the other's record, and a
    case with no record is wedged (PR #990 review minor)."""
    os.makedirs(state_dir, exist_ok=True)
    with open(os.path.join(state_dir, "state.lock"), "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def log(state_dir, **row):
    os.makedirs(state_dir, exist_ok=True)
    with open(os.path.join(state_dir, "log.jsonl"), "a") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")


def archive_password(create):
    r = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
                       capture_output=True, text=True)
    if r.returncode == 0 and r.stdout.strip():
        return r.stdout.strip()
    if not create:
        raise SystemExit("no keychain entry %s" % KEYCHAIN_SERVICE)
    pw = secrets.token_urlsafe(32)
    # `security -i` reads the command on stdin, so the password never sits in argv
    # where `ps` shows it to every local process. token_urlsafe has no spaces.
    subprocess.run(["security", "-i"], check=True, text=True, capture_output=True,
                   input="add-generic-password -a storage-move -s %s -w %s\n" % (KEYCHAIN_SERVICE, pw))
    r = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
                       capture_output=True, text=True)
    if r.stdout.strip() != pw:
        raise SystemExit("keychain write for %s did not read back" % KEYCHAIN_SERVICE)
    return pw


def drive_mount_ok(drive_dir):
    """True for an EXISTING folder with a `CloudStorage/GoogleDrive-*` ancestor.
    PR #975 review, major 2: makedirs on a signed-out or mistyped Drive path made
    a same-disk "offsite" copy that was recorded as verified. What this proves:
    the folder already exists and its path has the Drive shape, so a typo or a
    signed-out account (whose folder is gone) refuses. What it does not prove:
    that the folder is a live File Provider mount. A hand-made folder with that
    name passes; mark-drive's uploaded flag is the check that Google has it."""
    if not drive_dir or not os.path.isdir(drive_dir):
        return False
    d = os.path.abspath(drive_dir)
    while os.path.dirname(d) != d:
        parent = os.path.dirname(d)
        if os.path.basename(d).startswith("GoogleDrive-") and os.path.basename(parent) == "CloudStorage":
            return True
        d = parent
    return False


def _dev(path):
    return os.stat(path).st_dev


def second_volume_ok(dest_root, repo):
    """The archive folder's parent must already exist and sit on a different
    filesystem than the repo. PR #990 review, major: makedirs on --dest let the
    tool create its own "second volume" on the disk it was freeing, verify it,
    and then clear the originals for removal. Same shape as the --drive-dir fix."""
    parent = os.path.dirname(os.path.abspath(dest_root))
    return os.path.isdir(parent) and _dev(parent) != _dev(repo)


def archive_case(case, repo, cases_rel, dest_root, drive_dir, state_dir, apply, make_dmg=True):
    src = os.path.join(repo, cases_rel, case)
    dest = os.path.join(dest_root, case)
    if not os.path.isdir(src):
        raise SystemExit("missing case folder: %s" % src)
    # PR #975 review, major 1: after `remove` the source is only the stub, and a
    # re-run rebuilt the manifest as {} and overwrote the Drive dmg with an empty
    # one while printing success. A case is archived once; any trace refuses.
    if case in load_state(state_dir):
        raise SystemExit("%s: already archived (state.json has it); refusing to rebuild" % case)
    if os.path.exists(os.path.join(src, STUB)):
        raise SystemExit("%s: %s present, the source was already archived" % (case, STUB))
    if make_dmg and not drive_mount_ok(drive_dir):
        raise SystemExit("--drive-dir is not an existing folder in a Google Drive mount: %s" % drive_dir)
    if not second_volume_ok(dest_root, repo):
        raise SystemExit("--dest must sit in an existing folder on another volume than the repo: %s" % dest_root)
    src_m = {k: v for k, v in manifest(src).items() if k != STUB}
    if not src_m:
        raise SystemExit("%s: no files to archive" % case)
    print("%s: %d files" % (case, len(src_m)))
    if not apply:
        print("  dry: would copy to %s and build %s.dmg" % (dest, case))
        return
    os.makedirs(dest_root, exist_ok=True)
    shutil.copytree(src, dest, symlinks=True, dirs_exist_ok=True)
    dest_m = {k: v for k, v in manifest(dest).items() if k != STUB}
    bad = [k for k, v in src_m.items() if dest_m.get(k) != v]
    if bad:
        raise SystemExit("%s: %d files differ after copy, first: %s" % (case, len(bad), bad[0]))
    os.makedirs(state_dir, exist_ok=True)
    with open(os.path.join(state_dir, case + ".manifest.json"), "w") as f:
        json.dump(src_m, f, indent=1, sort_keys=True)
    rec = {"source": src, "dest": dest, "files": len(src_m)}
    if make_dmg:
        dmg = os.path.join(dest_root, case + ".dmg")
        if os.path.exists(dmg):
            # hdiutil refuses to overwrite. A timestamped name keeps every earlier
            # generation; one fixed .prev slot dropped the oldest on the third run.
            os.replace(dmg, "%s.prev-%s" % (dmg, time.strftime("%Y%m%dT%H%M%S")))
        pw = archive_password(create=True)
        subprocess.run(["hdiutil", "create", "-quiet", "-encryption", "AES-256", "-stdinpass",
                        "-srcfolder", src, "-volname", case, "-format", "UDZO", dmg],
                       input=pw, text=True, check=True)
        rec["dmg"] = dmg
        rec["dmg_md5"] = sha256(dmg, "md5")
        rec["dmg_size"] = os.path.getsize(dmg)
        shutil.copy2(dmg, os.path.join(drive_dir, case + ".dmg"))
        rec["drive_path"] = os.path.join(drive_dir, case + ".dmg")
    with open(os.path.join(src, STUB), "w") as f:
        f.write("# Archived %s\n\nStorage copy: %s\nDrive copy: %s\nFiles: %d\n"
                "Drive dmg password: macOS keychain, service %s\nTicket: ASK-6171\n"
                % (case, dest, rec.get("drive_path", "none"), len(src_m), KEYCHAIN_SERVICE))
    with state_lock(state_dir):
        state = load_state(state_dir)
        state[case] = rec
        save_state(state_dir, state)
    log(state_dir, action="archive", case=case, files=len(src_m), dmg_md5=rec.get("dmg_md5"))
    print("  archived: %d files verified, dmg md5 %s" % (len(src_m), rec.get("dmg_md5")))


def mark_drive(case, md5, state_dir, drive_size=None, uploaded_flag=None):
    """Record that the Drive copy is good. Two accepted proofs, and the state names
    which one was used:
      md5   the md5 Google reports equals the local dmg md5;
      size  Google's API reports the exact local byte size AND macOS reports the
            File Provider item uploaded (kMDItemIsUploaded = 1).
    Why size exists (2026-12-01): the Drive connector exposes no md5Checksum, and
    this macOS has no `fileproviderctl evict`, so re-reading the file hashes the
    local staged bytes, not Google's. A hash of the local copy would be a fake
    match; size plus the uploaded flag is the honest weaker proof. The content
    proof is the Storage copy's sha256 manifest."""
    with state_lock(state_dir):
        _mark_drive_locked(case, md5, state_dir, drive_size, uploaded_flag)


def _mark_drive_locked(case, md5, state_dir, drive_size, uploaded_flag):
    state = load_state(state_dir)
    rec = state.get(case)
    if not rec or "dmg_md5" not in rec:
        raise SystemExit("%s: not archived with a dmg" % case)
    if md5:
        if md5.strip().lower() != rec["dmg_md5"]:
            raise SystemExit("%s: Drive md5 %s != local %s" % (case, md5, rec["dmg_md5"]))
        method = "md5"
    elif drive_size is not None:
        local = rec.get("dmg_size")
        if local is None and rec.get("dmg") and os.path.exists(rec["dmg"]):
            local = os.path.getsize(rec["dmg"])
        if int(drive_size) != local:
            raise SystemExit("%s: Drive size %s != local %s" % (case, drive_size, local))
        if uploaded_flag != 1:
            raise SystemExit("%s: macOS does not report the Drive item uploaded" % case)
        method = "size+uploaded-flag"
    else:
        raise SystemExit("%s: give --md5, or --drive-size with --uploaded-flag" % case)
    rec["drive_md5_verified"] = True
    rec["drive_verify_method"] = method
    save_state(state_dir, state)
    log(state_dir, action="mark-drive", case=case, method=method, md5=md5, drive_size=drive_size)
    print("%s: Drive copy verified (%s)" % (case, method))


def untracked(repo, rel):
    """Files git does not track under rel (ignored files included). Tracked files
    are never removal candidates: the sparse checkout and git own them."""
    out = subprocess.run(["git", "-C", repo, "ls-files", "--others", "-z", "--", rel],
                         capture_output=True, check=True).stdout
    return [p for p in out.decode().split("\0") if p]


def removal_plan(case, repo, cases_rel, state_dir, require_drive=True):
    state = load_state(state_dir)
    rec = state.get(case)
    if not rec:
        return [], ["%s: not archived" % case]
    if require_drive and not rec.get("drive_md5_verified"):
        return [], ["%s: Drive copy not verified" % case]
    mpath = os.path.join(state_dir, case + ".manifest.json")
    if not os.path.exists(mpath):
        return [], ["%s: manifest missing at %s" % (case, mpath)]
    with open(mpath) as f:
        archived = json.load(f)
    rel_case = os.path.join(cases_rel, case)
    keep, problems = [], []
    for p in untracked(repo, rel_case):
        # NFC is the manifest KEY only; paths keep the bytes git gave us. ext4 does
        # not match an NFC name to an NFD file the way APFS does, so joining the
        # NFC key flagged a byte-identical archived file on Linux CI (PR #991,
        # ASK-6421). copytree kept the source's bytes, so the raw name is right.
        raw_rel = os.path.relpath(p, rel_case)
        rel = nfc(raw_rel)
        if rel == STUB:
            continue
        full = os.path.join(repo, p)
        dest_file = os.path.join(rec["dest"], raw_rel)
        if os.path.islink(full):
            ok = archived.get(rel) == "link:" + os.readlink(full)
        else:
            ok = (archived.get(rel) is not None and archived.get(rel) == sha256(full)
                  and os.path.exists(dest_file) and sha256(dest_file) == archived[rel])
        if ok:
            keep.append(full)
        else:
            problems.append("changed or missing from archive: %s" % p)
    return keep, problems


def remove(paths, apply, stop_at):
    """Delete paths; prune emptied folders up to, never including, stop_at (the
    case folder). The old loop had no boundary and climbed past --repo."""
    stop = os.path.abspath(stop_at)
    done = 0
    for p in paths:
        if not apply:
            continue
        if not os.path.abspath(p).startswith(stop + os.sep):
            raise SystemExit("refusing path outside %s: %s" % (stop, p))
        os.remove(p)
        done += 1
        d = os.path.dirname(os.path.abspath(p))
        while d != stop and d.startswith(stop + os.sep) and not os.listdir(d):
            os.rmdir(d)
            d = os.path.dirname(d)
    return done


def _isatty():
    return sys.stdin.isatty()


def confirm_interactive(cases):
    if not _isatty():
        print("refused: remove --apply needs an interactive terminal (run it in your own shell)")
        return False
    want = " ".join(cases)
    got = input("type the case names to remove, space separated:\n  %s\n> " % want)
    if got.strip() != want:
        print("refused: typed names do not match")
        return False
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description="archive approved cases to Storage + Drive (ASK-6171)")
    ap.add_argument("command", choices=["archive", "mark-drive", "plan-removal", "remove"])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--cases-rel", default="q-investigate/investigations")
    ap.add_argument("--case", action="append", required=True)
    ap.add_argument("--dest", help="archive folder on the second volume (archive needs it)")
    ap.add_argument("--drive-dir", help="existing folder inside the Google Drive mount (archive needs it)")
    ap.add_argument("--state-dir", default=STATE_DIR)
    ap.add_argument("--md5")
    ap.add_argument("--drive-size", type=int, help="byte size Google's API reports")
    ap.add_argument("--uploaded-flag", type=int, help="kMDItemIsUploaded from mdls (must be 1)")
    ap.add_argument("--apply", action="store_true", help="default is a dry run")
    a = ap.parse_args(argv)
    if a.command == "archive":
        if not a.dest or not a.drive_dir:
            ap.error("archive needs --dest and --drive-dir")
        for c in a.case:
            archive_case(c, a.repo, a.cases_rel, a.dest, a.drive_dir, a.state_dir, a.apply)
        return 0
    if a.command == "mark-drive":
        if len(a.case) != 1:
            ap.error("mark-drive takes exactly one --case")
        mark_drive(a.case[0], a.md5 or "", a.state_dir, a.drive_size, a.uploaded_flag)
        return 0
    if a.command == "remove" and a.apply and not confirm_interactive(a.case):
        return 2
    total_bad = 0
    for c in a.case:
        keep, problems = removal_plan(c, a.repo, a.cases_rel, a.state_dir)
        for p in problems:
            print("  SKIP %s" % p)
        total_bad += len(problems)
        if a.command == "remove" and a.apply:
            stop = os.path.join(a.repo, a.cases_rel, c)
            try:
                n = remove(keep, True, stop)
            except OSError as e:
                # A partial removal must leave a log row; files are already gone.
                log(a.state_dir, action="remove-partial", case=c, error=str(e))
                raise SystemExit("%s: removal stopped part way: %s" % (c, e))
            log(a.state_dir, action="remove", case=c, files=n)
            print("%s: removed %d untracked files" % (c, n))
        else:
            print("%s: %d untracked files would be removed (dry)" % (c, len(keep)))
    return 1 if total_bad else 0


if __name__ == "__main__":
    sys.exit(main())
