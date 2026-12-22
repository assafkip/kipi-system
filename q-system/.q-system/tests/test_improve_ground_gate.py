"""Tests for improve-ground-gate.py (ASK-5804).

The founder ordered a hook, not a memory note, after #885 to #888 built a
parallel gate next to an existing switch. These pin the five behaviours the
ticket names plus the active-ticket source. Every case runs the hook as a
subprocess with a temp CLAUDE_PROJECT_DIR and an empty temp lessons corpus,
so no case reads or writes a live data path and the verdict comes only from
improve_ground's KNOWN_BUILT table and the docstring under test.

Lesson held here: tickets-must-name-the-code-and-the-check-not-just-a-plan (ASK-7701).
"""
from __future__ import annotations

import importlib.util
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
HOOK = REPO / "q-system/.q-system/scripts/improve-ground-gate.py"
GROUND = REPO / "plugins/kipi-core/skills/improve/scripts/improve_ground.py"
# A real, existing script's docstring, never an invented one: what a new
# duplicate of the morning-brief deadman would open with.
REAL_DOC = (REPO / "q-system/.q-system/scripts/morning-brief-deadman.py").read_text().split('"""')[1]
NEW_DOC = "Convert sqlite rows into iCalendar VEVENT blocks for a calendar export."


def _run(tmp_path, file_path, content, tool="Write", ground=GROUND, extra_env=None):
    corpus = tmp_path / "lessons"
    corpus.mkdir(exist_ok=True)
    (tmp_path / "t").mkdir(exist_ok=True)
    # HOME and TMPDIR pinned: the review harness runs this suite with TMPDIR
    # under ~/.config/kipi/review-scratch (PR #892 round 2, 5 tests red there).
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path / "repo"), "TMPDIR": str(tmp_path / "t"),
           "HOME": str(tmp_path / "home"),
           "KIPI_IMPROVE_GROUND": str(ground), "KIPI_LESSONS_CORPORA": str(corpus)}
    env.update(extra_env or {})
    (tmp_path / "repo").mkdir(exist_ok=True)
    payload = {"tool_name": tool, "tool_input": {"file_path": str(file_path), "content": content}}
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload),
                          capture_output=True, text=True, env=env, timeout=30)


def _script(doc):
    return f'#!/usr/bin/env python3\n"""{doc}"""\nimport sys\n'


def _target(tmp_path, rel="repo/plugins/kipi-core/scripts/new_thing.py"):
    return tmp_path / rel


def test_a_new_file_describing_something_built_is_blocked_naming_it(tmp_path):
    r = _run(tmp_path, _target(tmp_path), _script(REAL_DOC))
    assert r.returncode == 2 and "BLOCKED" in r.stderr, r.stderr
    assert "morning-brief" in r.stderr and "BLOCKED" in r.stderr


def test_a_new_file_for_something_new_passes(tmp_path):
    r = _run(tmp_path, _target(tmp_path), _script(NEW_DOC))
    assert r.returncode == 0, r.stderr
    assert "BLOCKED" not in r.stderr


def test_an_existing_path_or_an_edit_fast_exits(tmp_path):
    existing = _target(tmp_path)
    existing.parent.mkdir(parents=True)
    existing.write_text("x\n")
    assert _run(tmp_path, existing, _script(REAL_DOC)).returncode == 0
    r = _run(tmp_path, _target(tmp_path, "repo/plugins/kipi-core/scripts/other.py"), _script(REAL_DOC), tool="Edit")
    assert r.returncode == 0 and r.stderr == ""


def test_a_path_outside_the_four_globs_fast_exits(tmp_path):
    r = _run(tmp_path, tmp_path / "repo/q-system/output/notes.py", _script(REAL_DOC))
    assert r.returncode == 0 and r.stderr == ""


def test_config_kipi_is_in_scope(tmp_path):
    home = tmp_path / "home"
    (home / ".config/kipi").mkdir(parents=True)
    r = _run(tmp_path, home / ".config/kipi/new-switch.py", _script(REAL_DOC), extra_env={"HOME": str(home)})
    assert r.returncode == 2 and "BLOCKED" in r.stderr, r.stderr


def test_a_missing_or_failing_improve_ground_passes_with_the_note(tmp_path):
    r = _run(tmp_path, _target(tmp_path), _script(REAL_DOC), ground=tmp_path / "absent.py")
    assert r.returncode == 0 and "did not check" in r.stderr
    broken = tmp_path / "broken.py"
    broken.write_text("raise SystemExit('boom')\n")
    r = _run(tmp_path, _target(tmp_path), _script(REAL_DOC), ground=broken)
    assert r.returncode == 0 and "did not check" in r.stderr


def test_the_skip_marker_bypasses(tmp_path):
    r = _run(tmp_path, _target(tmp_path), _script(REAL_DOC) + "# improve-ground-skip: truly new\n")
    assert r.returncode == 0 and r.stderr == ""


def _ticket(tmp_path, title):
    repo = tmp_path / "repo"
    (repo / ".claude/state").mkdir(parents=True)
    (repo / ".prd-os/issues").mkdir(parents=True)
    (repo / ".prd-os/issues/ASK-1.md").write_text(f"---\nid: ASK-1\ntitle: {title}\n---\n")
    (repo / ".claude/state/active-issue.json").write_text(
        json.dumps({"issue_id": "ASK-1", "spec_path": ".prd-os/issues/ASK-1.md"}))


def test_a_ticket_that_names_a_built_thing_blocks(tmp_path):
    _ticket(tmp_path, "a deadman for the morning brief")
    r = _run(tmp_path, _target(tmp_path), _script(NEW_DOC))
    assert r.returncode == 2 and "BLOCKED" in r.stderr, r.stderr


def test_an_active_ticket_never_hides_a_duplicate_file(tmp_path):
    """PR #892 round 1: `ticket or docstring` let the ticket replace the file."""
    # A ticket improve_ground calls adopt. The scar title this used ("Fleet bills
    # the Claude plan ...") is already-built itself since ASK-5805; see below.
    _ticket(tmp_path, "Fleet counts review spend per PR in the weekly report")
    r = _run(tmp_path, _target(tmp_path), _script(REAL_DOC))
    assert r.returncode == 2 and "morning-brief-deadman.py" in r.stderr, r.stderr


def test_the_scar_ticket_now_blocks_on_the_switch_that_exists(tmp_path):
    """ASK-5805 (recall gap from PR #892): ASK-5782's own title got `adopt`, so
    the gate could not catch the parallel billing path it was built for."""
    _ticket(tmp_path, "Fleet bills the Claude plan, stops at 60% weekly")
    r = _run(tmp_path, _target(tmp_path), _script(REAL_DOC))
    assert r.returncode == 2 and "kipi-dispatch.sh" in r.stderr, r.stderr


def test_a_tilde_cite_blocks_on_the_file_under_home(tmp_path):
    """PR #916 round 1, minor 2: improve_ground cites ~/.config/kipi/usage-pacer.py
    as a ~ path; the gate expands it against HOME. No file there, no block."""
    doc = "Add a second weekly cap so the fleet stops at 60% of the plan."
    r = _run(tmp_path, _target(tmp_path), _script(doc))
    assert r.returncode == 0, r.stderr
    pacer = tmp_path / "home/.config/kipi/usage-pacer.py"
    pacer.parent.mkdir(parents=True)
    pacer.write_text("# the cap\n")
    r = _run(tmp_path, _target(tmp_path, "repo/plugins/kipi-core/scripts/new_thing2.py"), _script(doc))
    assert r.returncode == 2 and "usage-pacer.py" in r.stderr and "/home/" not in r.stderr.split("already built:")[1].splitlines()[0], r.stderr


def test_a_lesson_only_cite_is_advisory_not_a_block(tmp_path):
    """The corpus is test_improve_ground.py's own covered-idea fixture: recall
    weighs only terms shared by two lessons, so a lone invented lesson scores 0."""
    lessons = tmp_path / "lessons"
    lessons.mkdir()
    for slug, title, body in (
        ("every-stage-needs-its-own-trigger", "Every stage needs its own trigger",
         "a stage with no registered trigger is dead; list triggers, list stages, diff the two lists; launchd plist scheduler"),
        ("a-scheduled-job-runs-in-a-bare-environment", "A scheduled job runs in a bare environment",
         "a launchd plist trigger starts a job with no shell profile; test the stages under a stripped environment"),
        ("verify-the-copy-the-reader-actually-reads", "Verify the copy the reader actually reads",
         "the running system may load a different clone; grep the loaded copy, marketplace cache, plugin version"),
    ):
        (lessons / f"{slug}.md").write_text(
            f"---\nid: {slug}\nkind: pattern\ntitle: {title}\ndate: 2026-09-01\n---\n\n{body}\n")
    idea = "list every launchd plist trigger and diff it against the stages that should run"
    r = _run(tmp_path, _target(tmp_path), _script(idea))
    assert r.returncode == 0 and "advisory" in r.stderr and "every-stage-needs-its-own-trigger" in r.stderr, r.stderr


def test_a_fleet_worktree_under_config_kipi_is_in_scope(tmp_path):
    """PR #892 round 2: ~/.config/kipi/worktrees/<ticket>/ is a live lane root."""
    home = tmp_path / "home"
    target = home / ".config/kipi/worktrees/ask-1/q-system/.q-system/scripts/new-thing.py"
    r = _run(tmp_path, target, _script(REAL_DOC), extra_env={"HOME": str(home)})
    assert r.returncode == 2 and "BLOCKED" in r.stderr, r.stderr
    tree = home / ".config/kipi/review-trees/pr-1/q-system/.q-system/scripts/repro.py"
    assert _run(tmp_path, tree, _script(REAL_DOC), extra_env={"HOME": str(home)}).returncode == 0


def test_scratch_space_is_out_of_scope(tmp_path):
    home = tmp_path / "home"
    for rel in ("review-scratch/run.x", "some-job/state"):
        (home / ".config/kipi" / rel).mkdir(parents=True)
        r = _run(tmp_path, home / ".config/kipi" / rel / "repro.py", _script(REAL_DOC), extra_env={"HOME": str(home)})
        assert r.returncode == 0 and r.stderr == "", (rel, r.stderr)
    r = _run(tmp_path, _target(tmp_path), _script(REAL_DOC), extra_env={"TMPDIR": str(tmp_path)})
    assert r.returncode == 0 and r.stderr == ""


def test_a_new_test_file_is_out_of_scope(tmp_path):
    r = _run(tmp_path, _target(tmp_path, "repo/plugins/kipi-core/scripts/test_new_thing.py"), _script(REAL_DOC))
    assert r.returncode == 0 and r.stderr == ""


def _gate_module():
    spec = importlib.util.spec_from_file_location("improve_ground_gate_step0", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


LESSON_7680 = ("Lesson: Dependabot caps open pull requests at 5 and Renovate at 10, "
               "a ceiling worth copying for ticket caps [learned-lesson:80b7a7fa]")
LESSON_7680_ID = ("dependabot-caps-open-pull-requests-at-5-and-renovate-at-10-"
                  "a-ceiling-worth-copying-for-ticket-caps")


def test_lesson_step0_names_the_target_and_existing_test_instead_of_building(tmp_path):
    # The holder is explicit lesson metadata, not a lexical guess: the lesson
    # file names the code and the test, and the test names the lesson id.
    repo = _lesson_fixture(tmp_path, {
        f"q-system/lessons/{LESSON_7680_ID}.md":
            "---\n"
            f"id: {LESSON_7680_ID}\n"
            "kind: pattern\n"
            "title: Dependabot caps open pull requests at 5 and Renovate at 10, "
            "a ceiling worth copying for ticket caps\n"
            "date: 2026-12-21\n"
            "held_by: q-system/.q-system/scripts/test/test-worker-wip-ceiling.sh\n"
            "---\n",
        "q-system/.q-system/scripts/linear-worker.sh":
            "#!/usr/bin/env bash\n# WIP_CEILING=5: open fleet-own PRs hold new work\n",
        "q-system/.q-system/scripts/test/test-worker-wip-ceiling.sh":
            "#!/usr/bin/env bash\n"
            "# WIP ceiling: open fleet-own PRs hold new work in linear-worker.sh\n"
            "# mutant 9a turns case 1 red\n"
            f"# {LESSON_7680_ID}\n"
            "echo PASS\n",
        **_ordinary_files(),
    })
    out = _gate_module().lesson_step0(LESSON_7680, repo)
    assert out["decision"] == "already-done", out
    assert out["target"] == "q-system/.q-system/scripts/linear-worker.sh", out
    assert out["held_by"] == "q-system/.q-system/scripts/test/test-worker-wip-ceiling.sh", out
    assert "held_by: q-system/.q-system/scripts/test/test-worker-wip-ceiling.sh" in out["evidence"], out
    assert "mutant" in out["evidence"].lower(), out


LESSON_7645 = ("Lesson: Count runs already in flight before letting a shared budget admit another one "
               "[learned-lesson:13021fcb]\n\n"
               "What he learned: Before admitting a new run against a shared budget, count the ones "
               "already started, not just the ones not yet begun.\n"
               "Proof: A daily allowance near eighteen dollars was overshot past thirty three dollars "
               "because in flight runs kept finishing after new starts were blocked.\n"
               "Limit: Matters most when a single run can last long enough to cross a budget reset or "
               "cutoff point.")


def test_lesson_step0_a_spend_hold_names_the_ruling_and_its_test_not_build():
    out = _gate_module().lesson_step0(LESSON_7645, REPO)
    assert out["decision"] == "won't-fix", out
    assert out["rule"] == "RULE-2026-11-13-A", out
    assert out["test"] == "q-system/.q-system/tests/test_no_spend_cap.py", out
    assert "RULE-2026-11-13-A" in out["evidence"], out
    assert "test_no_spend_cap.py" in out["evidence"], out


def test_lesson_step0_the_work_unit_vocabulary_names_the_lessons_plural_runs():
    mod = _gate_module()
    assert "runs" in mod.WORK_TERMS, "the canonical spend lesson's work unit must be explicit"
    out = mod.lesson_step0(LESSON_7645, REPO)
    assert out["decision"] == "won't-fix", out
    assert out["rule"] == "RULE-2026-11-13-A", out


def _lesson_fixture(tmp_path, files):
    repo = tmp_path / "repo"
    for rel, body in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "t"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "fixture"], check=True)
    return repo


def _ordinary_files():
    return {f"ordinary_{i}.py": f"VALUE_{i} = {i}\n" for i in range(30)}


def test_lesson_step0_an_unheld_lesson_with_no_repo_scope_is_not_dispatched():
    text = ("Lesson: Zzqv flarn wobble the new qrxv pipeline [learned-lesson:abcdef]\n\n"
            "What he learned: Zzqv flarn wobble is a wholly new qrxv pipeline.")
    out = _gate_module().lesson_step0(text, REPO)
    assert out["decision"] == "needs-scope", out
    assert out["target"] == "" and out["test"] == "", out


def test_lesson_step0_a_test_that_does_not_name_the_code_cannot_hold_a_lesson(tmp_path):
    files = {
        "q-system/.q-system/scripts/pipeline_retry.py": "def run_pipeline():\n    retry()\n",
        "q-system/.q-system/scripts/test/test_unrelated.py":
            "# pipeline retry: negative control\ndef test_x():\n    assert True\n",
        **_ordinary_files(),
    }
    out = _gate_module().lesson_step0("Lesson: pipeline retry [learned-lesson:abcdef]",
                                      _lesson_fixture(tmp_path, files))
    assert out["decision"] != "already-done", out


def test_lesson_step0_a_capitalized_novel_term_does_not_make_a_holder(tmp_path):
    files = {
        "q-system/.q-system/scripts/pipeline_retry.py": "def run_pipeline():\n    retry()\n",
        "q-system/.q-system/scripts/test/test_unrelated.py":
            "# pipeline retry: negative control\n# pipeline_retry.py\n"
            "def test_x():\n    assert True\n",
        **_ordinary_files(),
    }
    out = _gate_module().lesson_step0("Lesson: Qrxv pipeline retry [learned-lesson:abcdef]",
                                      _lesson_fixture(tmp_path, files))
    assert out["decision"] != "already-done", out


def test_lesson_step0_incidental_overlap_does_not_make_a_holder(tmp_path):
    files = {
        "q-system/.q-system/scripts/pipeline_retry.py": "def run_pipeline():\n    retry()\n",
        "q-system/.q-system/scripts/test/test_unrelated.py":
            "# pipeline retry: negative control\n# pipeline_retry.py\n"
            "def test_x():\n    assert True\n",
        **_ordinary_files(),
    }
    out = _gate_module().lesson_step0("Lesson: qrxv pipeline retry [learned-lesson:abcdef]",
                                      _lesson_fixture(tmp_path, files))
    assert out["decision"] != "already-done", out
    assert out["held_by"] == "", out


def test_lesson_step0_no_distinctive_terms_is_not_already_done(tmp_path):
    files = {
        "q-system/.q-system/scripts/linear-worker.sh": "#!/usr/bin/env bash\necho worker\n",
        "q-system/.q-system/scripts/test/test_unrelated.py":
            "# Dependabot Renovate\n# linear-worker.sh\n# negative control\n"
            "def test_x():\n    assert True\n",
        **_ordinary_files(),
    }
    out = _gate_module().lesson_step0("Lesson: Dependabot Renovate [learned-lesson:abcdef]",
                                      _lesson_fixture(tmp_path, files))
    assert out["decision"] != "already-done", out


def test_lesson_step0_a_test_with_no_code_target_cannot_hold_a_lesson(tmp_path):
    files = {
        "q-system/.q-system/scripts/test/test_unrelated.py":
            "# pipeline retry: negative control\ndef test_x():\n    assert True\n",
        **_ordinary_files(),
    }
    out = _gate_module().lesson_step0("Lesson: pipeline retry [learned-lesson:abcdef]",
                                      _lesson_fixture(tmp_path, files))
    assert out["decision"] != "already-done", out
    assert out["target"] == "", out


def test_worker_dispatches_a_lesson_build_only_with_a_named_target_and_check():
    worker = (REPO / "q-system/.q-system/scripts/linear-worker.sh").read_text()
    assert 'if [ -z "$LESSON_TARGET" ] || [ -z "$LESSON_TEST" ]' in worker
    assert '"$LESSON_DECISION" = "needs-scope"' in worker
    assert "${LESSON_SCOPE_BLOCK:-}" in worker


def _worker_lesson_case():
    worker = (REPO / "q-system/.q-system/scripts/linear-worker.sh").read_text()
    start = worker.index('  LESSON_FIRST_LINE=')
    end = worker.index("\n  esac", start) + len("\n  esac")
    return worker[start:end]


def _run_worker_lesson_step0(tmp_path, payload, text=None):
    script_dir = tmp_path / "scripts"
    script_dir.mkdir(exist_ok=True)
    (script_dir / "improve-ground-gate.py").write_text(
        "import json\n"
        f"print(json.dumps({payload!r}))\n"
    )
    log = tmp_path / "worker.log"
    harness = tmp_path / "lesson-worker.sh"
    lesson_text = text if text is not None else 'Lesson: pipeline retry [learned-lesson:abcdef]'
    header = f"""#!/usr/bin/env bash
SCRIPT_DIR={shlex.quote(str(script_dir))}
TARGET_REPO={shlex.quote(str(tmp_path))}
ISSUE=ASK-TEST
STEP0_TEXT={shlex.quote(lesson_text)}
APPLY=0
DONE=0
LOG={shlex.quote(str(log))}
say() {{ printf '%s\\n' "$*"; }}
for _once in 1; do
"""
    harness.write_text(header + _worker_lesson_case()
                       + "\n  printf 'FELL THROUGH\\n'\ndone\n")
    p = subprocess.run(["bash", str(harness)], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stdout + p.stderr
    return p.stdout


def test_worker_never_dispatches_a_lesson_when_step0_has_no_usable_decision(tmp_path):
    for decision in ("", "not-a-lesson", "future-decision"):
        out = _run_worker_lesson_step0(tmp_path, {"decision": decision})
        assert "FELL THROUGH" not in out, (decision, out)
        assert "not dispatched" in out, (decision, out)

    out = _run_worker_lesson_step0(tmp_path, {
        "decision": "build", "target": "scripts/pipeline_retry.py",
        "test": "scripts/test/test_pipeline_retry.py",
    })
    assert "FELL THROUGH" in out, out
    assert "build scope" in out and "scripts/pipeline_retry.py" in out, out


def test_lesson_step0_a_matching_test_without_a_negative_case_still_builds(tmp_path):
    repo = tmp_path / "repo"
    (repo / "q-system/.q-system/scripts/test").mkdir(parents=True)
    (repo / "q-system/.q-system/scripts/linear-worker.sh").write_text(
        "#!/usr/bin/env bash\n# WIP ceiling: open PRs are counted before a new ticket starts\n")
    (repo / "q-system/.q-system/scripts/test/test-worker-wip-ceiling.sh").write_text(
        "#!/usr/bin/env bash\n# WIP ceiling at 5 open PRs\necho PASS\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "t"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "fixture"], check=True)
    out = _gate_module().lesson_step0(LESSON_7680, repo)
    assert out["decision"] == "build", out
    assert out["target"] == "q-system/.q-system/scripts/linear-worker.sh", out
    assert out["test"] == "q-system/.q-system/scripts/test/test-worker-wip-ceiling.sh", out


def test_already_done_held_reruns_the_named_test(tmp_path):
    tree = tmp_path / "tree"
    tree.mkdir()
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    subprocess.run(["git", "-C", str(tree), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(tree), "config", "user.name", "t"], check=True)
    holder = tree / "test-holder.sh"
    holder.write_text("#!/usr/bin/env bash\n# negative control: the check can fail\necho ok\n")
    subprocess.run(["git", "-C", str(tree), "add", "test-holder.sh"], check=True)
    subprocess.run(["git", "-C", str(tree), "commit", "-q", "-m", "holder"], check=True)
    evidence = tmp_path / "evidence.txt"
    evidence.write_text("held_by: test-holder.sh\nnegative: the control case goes red on the mutant\n")
    p = subprocess.run([sys.executable, str(HOOK), "--already-done-held", "--tree", str(tree),
                        "--evidence-file", str(evidence)], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "test-holder.sh" in p.stdout and "exit 0" in p.stdout, p.stdout

    evidence.write_text("held_by: test-holder.sh\n")
    p = subprocess.run([sys.executable, str(HOOK), "--already-done-held", "--tree", str(tree),
                        "--evidence-file", str(evidence)], capture_output=True, text=True, timeout=30)
    assert p.returncode == 1 and "negative" in p.stdout, p.stdout

    holder.write_text("#!/usr/bin/env bash\n# negative control: the check can fail\nexit 1\n")
    subprocess.run(["git", "-C", str(tree), "add", "test-holder.sh"], check=True)
    subprocess.run(["git", "-C", str(tree), "commit", "-q", "-m", "red"], check=True)
    evidence.write_text("held_by: test-holder.sh\nnegative: the control case goes red on the mutant\n")
    p = subprocess.run([sys.executable, str(HOOK), "--already-done-held", "--tree", str(tree),
                        "--evidence-file", str(evidence)], capture_output=True, text=True, timeout=30)
    assert p.returncode == 1 and "exited 1" in p.stdout, p.stdout

    p = subprocess.run([sys.executable, str(HOOK), "--already-done-held", "--tree", str(tree),
                        "--evidence-file", str(tmp_path / "none.txt")], capture_output=True, text=True, timeout=30)
    assert p.returncode == 1, p.stdout
    plain = tmp_path / "plain.txt"
    plain.write_text("recon proved the outcome already holds\n")
    p = subprocess.run([sys.executable, str(HOOK), "--already-done-held", "--tree", str(tree),
                        "--evidence-file", str(plain)], capture_output=True, text=True, timeout=30)
    assert (p.returncode, p.stdout.strip()) == (0, ""), (p.returncode, p.stdout)


def test_this_lesson_is_held_by_this_test_file():
    lesson = REPO / "q-system/lessons/tickets-must-name-the-code-and-the-check-not-just-a-plan.md"
    body = lesson.read_text()
    assert "held_by: q-system/.q-system/tests/test_improve_ground_gate.py" in body
    assert "tickets-must-name-the-code-and-the-check-not-just-a-plan" in Path(__file__).read_text()
