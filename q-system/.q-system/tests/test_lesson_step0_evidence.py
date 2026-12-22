"""ASK-7701: step 0 closes a lesson only on explicit evidence, never on a lexical guess.

The worker's step 0 names a target and check for every lesson ticket. An
already-done close must come from the lesson file's own held_by linkage (or the
canonical spend ruling), not from word overlap that a real 487-lesson audit
showed naming unrelated green tests. A dry pick must also name the no-build
close, or kipi-dispatch.sh sees no `[dry] would work` and dispatches nothing.
"""
from __future__ import annotations

import importlib.util
import shlex
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
HOOK = REPO / "q-system/.q-system/scripts/improve-ground-gate.py"
LESSON_7680 = ("Lesson: Dependabot caps open pull requests at 5 and Renovate at 10, "
               "a ceiling worth copying for ticket caps [learned-lesson:80b7a7fa]")
LESSON_7680_ID = ("dependabot-caps-open-pull-requests-at-5-and-renovate-at-10-"
                  "a-ceiling-worth-copying-for-ticket-caps")


def _gate_module():
    spec = importlib.util.spec_from_file_location("improve_ground_gate_step0_evidence", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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


def _lesson_7680_repo(tmp_path, holder_body=None, lesson_extra=""):
    holder = holder_body if holder_body is not None else (
        "#!/usr/bin/env bash\n"
        "# WIP ceiling: open fleet-own PRs hold new work in linear-worker.sh\n"
        "# mutant 9a turns case 1 red\n"
        f"# {LESSON_7680_ID}\n"
        "echo PASS\n"
    )
    return _lesson_fixture(tmp_path, {
        f"q-system/lessons/{LESSON_7680_ID}.md":
            "---\n"
            f"id: {LESSON_7680_ID}\n"
            "kind: pattern\n"
            "title: Dependabot caps open pull requests at 5 and Renovate at 10, "
            "a ceiling worth copying for ticket caps\n"
            "date: 2026-12-21\n"
            "held_by: q-system/.q-system/scripts/test/test-worker-wip-ceiling.sh\n"
            f"{lesson_extra}"
            "---\n",
        "q-system/.q-system/scripts/linear-worker.sh":
            "#!/usr/bin/env bash\n# WIP_CEILING=5: open fleet-own PRs hold new work\n",
        "q-system/.q-system/scripts/test/test-worker-wip-ceiling.sh": holder,
        **_ordinary_files(),
    })


def test_lesson_step0_lexical_overlap_alone_cannot_close_a_lesson(tmp_path):
    # Every title term is in the test, the test names code, and it has a
    # negative. That is still not evidence the test holds THIS lesson.
    repo = _lesson_fixture(tmp_path, {
        "q-system/.q-system/scripts/design_round.py": "def approved():\n    return True\n",
        "q-system/.q-system/scripts/test/test_design_round.py":
            "# a design round compounds on the version the founder approved\n"
            "# negative control: the mutant goes red\n"
            "# design_round.py\n"
            "def test_x():\n    assert True\n",
        **_ordinary_files(),
    })
    out = _gate_module().lesson_step0(
        "Lesson: A design round compounds on the version the founder approved "
        "[learned-lesson:abcdef12]", repo)
    assert out["decision"] != "already-done", out


def test_lesson_step0_a_published_lesson_without_held_by_cannot_be_closed(tmp_path):
    title = "A design round compounds on the version the founder approved"
    repo = _lesson_fixture(tmp_path, {
        "q-system/lessons/a-design-round-compounds-on-the-approved-baseline.md":
            "---\n"
            "id: a-design-round-compounds-on-the-approved-baseline\n"
            "kind: pattern\n"
            f"title: {title}\n"
            "date: 2026-12-21\n"
            "prose_accepted: 2026-12-21 no deterministic check for this fixture\n"
            "---\n",
        "q-system/.q-system/scripts/design_round.py": "def approved():\n    return True\n",
        "q-system/.q-system/scripts/test/test_design_round.py":
            "# a design round compounds on the version the founder approved\n"
            "# negative control: the mutant goes red\n"
            "# design_round.py\n"
            "def test_x():\n    assert True\n",
        **_ordinary_files(),
    })
    out = _gate_module().lesson_step0(f"Lesson: {title} [learned-lesson:abcdef12]", repo)
    assert out["decision"] != "already-done", out


def test_lesson_step0_an_explicit_holder_must_name_the_lesson_id(tmp_path):
    repo = _lesson_7680_repo(
        tmp_path,
        holder_body=(
            "#!/usr/bin/env bash\n"
            "# Dependabot caps open pull requests at 5 and Renovate at 10, "
            "a ceiling worth copying for ticket caps in linear-worker.sh\n"
            "# mutant 9a turns case 1 red\n"
            "echo PASS\n"
        ),
    )
    out = _gate_module().lesson_step0(LESSON_7680, repo)
    assert out["decision"] != "already-done", out


def test_lesson_step0_an_explicit_holder_must_have_a_negative_case(tmp_path):
    repo = _lesson_7680_repo(
        tmp_path,
        holder_body=(
            "#!/usr/bin/env bash\n"
            "# WIP ceiling: open fleet-own PRs hold new work in linear-worker.sh\n"
            f"# {LESSON_7680_ID}\n"
            "echo PASS\n"
        ),
    )
    out = _gate_module().lesson_step0(LESSON_7680, repo)
    assert out["decision"] != "already-done", out


def test_real_lesson_uses_its_explicit_held_by_not_the_lexical_guess():
    # The old lexical score named test_destructive_op_deny_anchor.py for this
    # title. The lesson file names the holder, so that is the only answer.
    out = _gate_module().lesson_step0(
        "Lesson: A design round compounds on the version the founder approved "
        "[learned-lesson:abcdef12]", REPO)
    assert out["decision"] == "already-done", out
    assert out["held_by"] == "q-system/.q-system/scripts/test_memory_rulings_held_f2.py", out


def test_real_lesson_without_held_by_is_not_closed_by_lexical_overlap():
    out = _gate_module().lesson_step0(
        "Lesson: A belief about what a guard blocks is not evidence until the "
        "guard has run [learned-lesson:abcdef12]", REPO)
    assert out["decision"] != "already-done", out


def test_lesson_step0_a_lesson_file_without_an_id_cannot_close(tmp_path):
    repo = _lesson_7680_repo(tmp_path)
    lesson = repo / f"q-system/lessons/{LESSON_7680_ID}.md"
    lesson.write_text(lesson.read_text().replace(f"id: {LESSON_7680_ID}\n", ""))
    out = _gate_module().lesson_step0(LESSON_7680, repo)
    assert out["decision"] != "already-done", out


def test_lesson_step0_credit_and_gate_words_are_not_a_spend_ruling():
    out = _gate_module().lesson_step0(
        "Lesson: Gate external-facing claims on truth, handling and credit, "
        "not just shape [learned-lesson:abcdef12]", REPO)
    assert out["decision"] != "won't-fix", out


def test_lesson_step0_a_cost_ceiling_is_not_a_spend_admission_ruling():
    out = _gate_module().lesson_step0(
        "Lesson: Compare a new cost against its ceiling, not against its old cost "
        "[learned-lesson:abcdef12]", REPO)
    assert out["decision"] != "won't-fix", out


def test_lesson_step0_spend_words_in_the_body_do_not_make_a_ruling():
    out = _gate_module().lesson_step0(
        "Lesson: A design round compounds on the version the founder approved "
        "[learned-lesson:abcdef12]\n\n"
        "What he learned: the worker must gate its budget before a build.",
        REPO)
    assert out["decision"] != "won't-fix", out


def test_lesson_step0_removing_a_spend_cap_is_not_a_spend_admission_ruling():
    removed = _gate_module().lesson_step0(
        "Lesson: Remove all token budget caps from the dispatcher and worker "
        "[learned-lesson:abcdef12]", REPO)
    assert removed["decision"] != "won't-fix", removed

    added = _gate_module().lesson_step0(
        "Lesson: Add a token budget cap to the dispatcher worker "
        "[learned-lesson:abcdef12]", REPO)
    assert added["decision"] == "won't-fix", added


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


def test_worker_an_ordinary_ticket_that_mentions_the_marker_still_dispatches(tmp_path):
    out = _run_worker_lesson_step0(
        tmp_path,
        {"decision": "not-a-lesson"},
        text=("Ordinary worker change\n\n"
              "See [learned-lesson:abcdef] in the notes for context."),
    )
    assert "FELL THROUGH" in out, out
    assert "not dispatched" not in out, out


def test_worker_dry_pick_names_the_no_build_close_of_an_already_done_lesson(tmp_path):
    out = _run_worker_lesson_step0(tmp_path, {
        "decision": "already-done",
        "line": "step 0 ASK-TEST: already done, held_by test-holder.sh",
        "evidence": "held_by: test-holder.sh\nnegative: the mutant goes red\n",
    })
    assert "[dry] would exit already-done ASK-TEST" in out, out
    assert "[dry] would work ASK-TEST" in out, out


def test_worker_dry_pick_names_the_no_build_close_of_a_wont_fix_lesson(tmp_path):
    out = _run_worker_lesson_step0(tmp_path, {
        "decision": "won't-fix",
        "line": "step 0 ASK-TEST: won't-fix, RULE-2026-11-13-A",
        "evidence": "won't-fix: RULE-2026-11-13-A already rules this out. No build.\n",
    })
    assert "[dry] would exit already-done ASK-TEST (won't-fix)" in out, out
    assert "[dry] would work ASK-TEST" in out, out