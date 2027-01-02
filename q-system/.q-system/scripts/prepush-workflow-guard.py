#!/usr/bin/env python3
"""Pre-push: a workflow that could post a required check's green does not leave this Mac (ASK-3829, sp-14f2ae1c).

Called from lefthook.yml `pre-push`. Test: q-system/.q-system/tests/test_prepush_workflow_guard.py

WHY. A workflow on a branch posts as the same GitHub app as main's own judge. With auto merge on, GitHub merged
3 seconds after such a fake (PR #1881), so looking afterwards is too late. A job that is only NAMED like the check
is enough, without any right (PR #1885).

WHAT IT DOES NOT STOP: a push from another machine, GitHub's web editor, another hook path, a token kept as a
secret, a check name put together inside a script, a branch that changes this file, what verify.yml, validate.yml
and the reviewer files do on their own branch, and road.yml started by hand on a branch. Main's road.yml `look`
finds a fake kipi/road afterwards.
"""
import json
import re
import subprocess
import sys

# The one list: every check that main requires or will require, and the files that may answer under its name.
OWNERS = {"kipi/road": ("road.yml",), "verify": ("verify.yml",), "validate": ("validate.yml",),
          "kipi/reviewer-approved": ("reviewer-floor.yml", "reviewer-hosted.yml")}
HELP = ("workflow guard: road.yml, verify.yml, validate.yml and the reviewer files may change without a new right, "
        "start or foreign name; anything else that needs to post needs its own decision with Sana.")


def git(*args):
    done = subprocess.run(["git", *args], capture_output=True, text=True, errors="replace")
    if done.returncode:
        raise RuntimeError(f"git {args[0]} failed: {done.stderr.strip()}")
    return done.stdout


def write_rights(doc):
    """Which of the two rights that can make a check the workflow or one of its jobs asks for."""
    blocks = [doc.get("permissions"), *(job.get("permissions") for job in doc["jobs"].values())]
    found = {kind for block in blocks if isinstance(block, dict) for kind in ("statuses", "checks")
             if kind in block and str(block[kind]).strip().lower() not in ("read", "none")}
    if any(isinstance(block, str) and block.strip().lower() == "write-all" for block in blocks):
        found.update(("statuses", "checks"))
    # A missing block is fine: this repo's default is read (asked 2026-12-29).
    return found


def events(doc):
    value = doc.get(True, doc.get("on"))   # PyYAML reads the key `on` as True
    if isinstance(value, (list, dict)):
        return {str(item) for item in value}
    return {str(value)} if value is not None else set()


def same_name(shown, check):
    # An expression can become anything, so it matches anything.
    parts = re.split(r"\$\{\{.*?\}\}", str(shown).strip().lower(), flags=re.S)
    return re.fullmatch(".*".join(re.escape(part) for part in parts), check) is not None


def posts_name(text, check):
    if "/" in check:
        return check in text
    name = re.escape(check)
    plain = rf"(?:context|name)\s*=\s*{name}(?![\w/-])"
    quoted = rf"(?:context|name)(?:\\?[\"'])?\s*(?:=|:)\s*\\?[\"']{name}(?![\w/-])"
    return bool(re.search(plain, text) or re.search(quoted, text))


def judge(path, tip, base, yaml):
    try:
        doc = yaml.safe_load(git("show", f"{tip}:{path}"))
    except yaml.YAMLError:
        return ["not readable YAML"]
    jobs = doc.get("jobs") if isinstance(doc, dict) else None
    if not isinstance(jobs, dict) or any(not isinstance(job, dict) for job in jobs.values()):
        return ["not a mapping with mapping jobs whose values are mappings"]
    filename = path.rsplit("/", 1)[-1]
    foreign = [check for check, files in OWNERS.items() if filename not in files]
    current = write_rights(doc)
    inherited, allowed = set(), {"workflow_run", "schedule"}   # these two run main's file only
    is_owner = len(foreign) < len(OWNERS)
    if is_owner and base and git("ls-tree", base, "--", path):
        old = yaml.safe_load(git("show", f"{base}:{path}"))
        inherited, allowed = write_rights(old), allowed | events(old)
    reasons = [f"new {kind} write right" for kind in sorted(current - inherited)]
    # Asked without any right too: a job under the check's own name needs none.
    if is_owner:
        reasons += [f"new start event: {event}" for event in sorted(events(doc) - allowed)]
    for job_id, job in jobs.items():
        shown = job.get("name") or job_id
        reasons += [f"job {job_id} has foreign check name {check}" for check in foreign if same_name(shown, check)]
        content = {key: value for key, value in job.items() if key != "permissions"}
        dumped = json.dumps([content, doc.get("env")], default=str)
        if any(word in dumped for word in ("statuses", "check-runs", "createCommitStatus", "checks.create")):
            reasons += [f"job {job_id} can post foreign check {check}" for check in foreign
                        if posts_name(dumped, check)]
        for step in job.get("steps") or []:
            if not isinstance(step, dict) or "uses" not in step:
                continue
            inputs = json.dumps(step.get("with") or {}, default=str)
            reasons += [f"job {job_id} can post foreign check {check} through marketplace action {step['uses']}"
                        for check in foreign if posts_name(inputs, check)]
    return reasons


def main():
    yaml, refused = None, []
    for line in sys.stdin:
        fields = line.split()
        if len(fields) != 4:
            raise ValueError("invalid pre-push input line")
        tip = fields[1]
        if set(tip) == {"0"}:
            continue
        merge = subprocess.run(["git", "merge-base", "origin/main", tip], capture_output=True, text=True)
        base = merge.stdout.strip() if merge.returncode == 0 else None
        if base:
            # -z: without it git puts a name with other letters in quotes, and its ending is no longer .yml
            paths = git("diff", "-z", "--name-only", "--no-renames", "--diff-filter=d", base, tip,
                        "--", ".github/workflows/").split("\0")
        else:
            paths = git("ls-tree", "-r", "-z", "--name-only", tip, "--", ".github/workflows/").split("\0")
        paths = [path for path in paths if path.endswith((".yml", ".yaml"))]
        if paths and yaml is None:
            try:
                import yaml
            except Exception as exc:
                raise RuntimeError(f"cannot import yaml: {exc}") from exc
        for path in paths:
            refused += [f"{path}: {reason}" for reason in judge(path, tip, base, yaml)]
    for reason in refused:
        print(f"workflow guard: REFUSED. {reason}".replace("\n", " "), file=sys.stderr)
    if refused:
        print(HELP, file=sys.stderr)
    return bool(refused)


if __name__ == "__main__":
    try:
        status = main()
    except Exception as exc:
        print(f"workflow guard: REFUSED. .github/workflows/: {str(exc).replace(chr(10), ' ')}", file=sys.stderr)
        print(HELP, file=sys.stderr)
        status = 1
    sys.exit(status)
