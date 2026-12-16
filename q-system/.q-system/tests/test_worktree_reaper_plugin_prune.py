#!/usr/bin/env python3
"""Pins the plugin-row prune call site in worktree-reaper.py (ASK-570).

Scar, 2026-12-15: removing a worktree orphans its installed_plugins.json row.
704 of the 741 @kipi rows named a directory this job had already deleted, and
runtime-plugin-freshness.py counts rows, so it read as "the running plugins are
stale" every day from August to December.

The call site lives here rather than in a new job because
com.kipi.worktree-reaper.plist already runs this script daily at 04:10 with
`--apply`, from __KIPI_REPO__ under /usr/bin/python3 -- the same reasoning the
hog sweep (ASK-5858) used, and the reason `sys.executable` is the interpreter.

Pinned: the reaper calls the prune on every run; a dry run passes no --apply; a
failing or missing prune never turns a successful reap into a failure.
"""
import importlib.util
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
REAPER = os.path.join(HERE, "..", "scripts", "worktree-reaper.py")
spec = importlib.util.spec_from_file_location("worktree_reaper_prune", REAPER)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class _Fake:
    """Records the commands run and returns a canned result."""

    def __init__(self, returncode=0, stdout="PASS: no dead 'kipi' rows", raises=None):
        self.calls = []
        self.returncode = returncode
        self.stdout = stdout
        self.raises = raises

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        if self.raises:
            raise self.raises
        return subprocess.CompletedProcess(cmd, self.returncode, self.stdout, "")


def _with_fake(fake, fn):
    real = mod.subprocess.run
    mod.subprocess.run = fake
    try:
        return fn()
    finally:
        mod.subprocess.run = real


def test_the_prune_script_the_reaper_names_exists():
    assert os.path.isfile(mod.PRUNE), mod.PRUNE
    assert os.path.basename(mod.PRUNE) == "prune-dead-plugin-rows.py"


def test_apply_run_passes_apply_to_the_prune():
    fake = _Fake()
    assert _with_fake(fake, lambda: mod.prune_plugin_rows(True)) == 0
    cmd = fake.calls[0][0]
    assert cmd[1] == mod.PRUNE
    assert "--apply" in cmd


def test_dry_run_never_passes_apply():
    fake = _Fake()
    _with_fake(fake, lambda: mod.prune_plugin_rows(False))
    assert "--apply" not in fake.calls[0][0]


def test_the_reaper_does_not_opt_out_of_the_refresh():
    """The daily job is the ONLY consumer that refreshes a live project row.

    `--no-refresh-live` exists for a dead-rows-only run; if this call site ever
    passed it, the 13 stale kipi-core rows on live worktrees would go back to
    having no code path at all and runtime-plugin-freshness.py would stay RED
    (PR #1229 review finding).
    """
    fake = _Fake()
    _with_fake(fake, lambda: mod.prune_plugin_rows(True))
    assert "--no-refresh-live" not in fake.calls[0][0], fake.calls[0][0]


def test_the_reported_line_names_the_reconcile_not_only_a_prune():
    import io
    import contextlib

    fake = _Fake(stdout="reconcile: removed=0 refreshed=4 skipped=0 apply=True")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        _with_fake(fake, lambda: mod.prune_plugin_rows(True))
    out = buf.getvalue()
    assert "reconcile" in out, out
    assert "refreshed=4" in out, out


def test_the_prune_is_bounded_by_a_timeout():
    fake = _Fake()
    _with_fake(fake, lambda: mod.prune_plugin_rows(True))
    assert fake.calls[0][1].get("timeout") == mod.PRUNE_TIMEOUT_S


def test_a_failed_prune_is_reported_not_raised():
    fake = _Fake(returncode=2, stdout="ERROR: unreadable")
    assert _with_fake(fake, lambda: mod.prune_plugin_rows(True)) == 2


def test_a_prune_that_cannot_run_at_all_returns_minus_one():
    fake = _Fake(raises=OSError("no python"))
    assert _with_fake(fake, lambda: mod.prune_plugin_rows(True)) == -1


def test_main_calls_the_prune_and_a_prune_failure_does_not_fail_the_reap():
    seen = {}

    def fake_prune(apply):
        seen["apply"] = apply
        return 2  # the prune failed

    real_hogs, real_run, real_cfg = mod.reap_hogs, mod.run, mod.load_config
    real_prune = mod.prune_plugin_rows
    mod.reap_hogs = lambda apply: []
    mod.load_config = lambda path=None: {}
    mod.run = lambda cfg, apply: {"failed": []}
    mod.prune_plugin_rows = fake_prune
    try:
        assert mod.main(["--apply"]) == 0
    finally:
        mod.reap_hogs, mod.run, mod.load_config = real_hogs, real_run, real_cfg
        mod.prune_plugin_rows = real_prune
    assert seen == {"apply": True}


if __name__ == "__main__":
    import sys

    fails = 0
    for _name, _fn in sorted(globals().items()):
        if _name.startswith("test_") and callable(_fn):
            try:
                _fn()
                print("ok   " + _name)
            except AssertionError as exc:
                fails += 1
                print(f"FAIL {_name}: {exc}")
    sys.exit(1 if fails else 0)
