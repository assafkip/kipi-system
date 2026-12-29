#!/usr/bin/env python3
"""review-outcome-watch.py, the daily outcome loop, replayed on real main data (ASK-7785).

Fixtures: captured `gh pr list --state merged`, `gh run list --branch main --event
push` and `git log origin/main` from assafkip/kipi-system, 2026-11-05 to
2026-12-21 (400 merged PRs, 800 push runs, 532 commits; commit bodies trimmed to
their revert lines, the only part find_reverts reads). The real script runs with
--prs-json/--runs-json/--commits-json, so nothing reaches GitHub; KIPI_ALERT_CAPTURE
keeps alert-to-linear.py off Linear; KIPI_STATE_DIR keeps state off
~/.local/state/kipi.

The defect it holds: the one-off watch saw CI red on main climb 2 -> 7 in
2026-12-10..17, filed once (ASK-7038, canceled as noise: no minimum sample, no
attribution), and went quiet.

Cases:
- replay 12-10..12-17 with no labels reads worse on ci_red (7 vs 1.25 a week) and
  files one ci red line;
- a red run whose FIRST RED commit is labelled flaky stops counting, and the
  continuation run on main (fd1de075 after 004e3a9e) follows its streak's label;
- the classified 7 (review-outcome-labels.json) leave 2, under the minimum sample;
- a sustained miss files again the next ISO week, never twice in one week;
- fix_forwards is reported and never alerts; rca_cites counts a dated RCA citing a
  PR merged in the 14 days before it; an unreadable source exits 1; the old --head argument still runs.
Mutant (run by hand, see the PR): drop the streak attribution in attribute_red
(first_red = the run's own head) and the continuation case goes RED.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "review-outcome-watch.py"
FX = HERE / "fixtures" / "review-outcome-watch"
PROD_LABELS = HERE.parent.parent / "review-outcome-labels.json"
W51 = "2026-12-17T00:00:00Z"        # window 12-10..12-17, the watch's closed window
FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("  ok: " if cond else "  FAIL: ") + msg)
    if not cond:
        FAILS.append(msg)


def reviews(root: Path) -> Path:
    """The reviewer's folder with its two round ledgers, empty until a case writes in it."""
    d = root / "pr-reviews"
    (d / "codex").mkdir(parents=True, exist_ok=True)
    for f in (d, d / "codex"):
        (f / ".work-rounds.jsonl").touch()
    return d


def run(root: Path, now: str, labels: Path | None = None, extra: list[str] | None = None,
        runs: Path = FX / "runs-main.json") -> subprocess.CompletedProcess:
    env = dict(os.environ, KIPI_STATE_DIR=str(root / "state"), KIPI_ALERT_CAPTURE=str(root / "alerts.txt"))
    env.pop("PYTEST_CURRENT_TEST", None)
    rca = root / "rca"
    rca.mkdir(exist_ok=True)
    empty = root / "no-labels.json"
    if labels is None and not empty.exists():
        empty.write_text('{"labels": {}}')
    cmd = [sys.executable, str(SCRIPT), "--repo", "assafkip/kipi-system", "--now", now,
           "--prs-json", str(FX / "prs-merged.json"), "--runs-json", str(runs),
           "--commits-json", str(FX / "commits-main.json"), "--rca-dir", str(rca),
           "--labels", str(labels or root / "no-labels.json"), "--reviews-dir", str(reviews(root)), *(extra or [])]
    return subprocess.run(cmd, capture_output=True, text=True, env=env)


def alerts(root: Path) -> list[str]:
    p = root / "alerts.txt"
    return p.read_text().splitlines() if p.exists() else []


def state(root: Path) -> dict:
    return json.loads((root / "state" / "review-outcome-watch.json").read_text())


def write_labels(root: Path, shas: dict[str, str]) -> Path:
    p = root / "labels.json"
    p.write_text(json.dumps({"labels": {s: {"class": c, "reason": "test", "ref": "test"} for s, c in shas.items()}}))
    return p


def case_replay_reads_worse_on_ci_red(root: Path) -> None:
    out = run(root, W51)
    check(out.returncode == 0, f"replay exits 0 (got {out.returncode}: {out.stderr[-300:]})")
    s = state(root)
    check(s["last_7_days"]["ci_red"] == 7, f"7 red push runs on main in 12-10..17 (got {s['last_7_days']['ci_red']})")
    check(s["baseline_per_week"]["ci_red"] == 1.25, f"baseline 5 in 28 days = 1.25 a week (got {s['baseline_per_week']['ci_red']})")
    check("ci_red" in s["worse"], f"ci_red reads worse (got {s['worse']})")
    ci = [line for line in alerts(root) if "ci red on main is worse" in line]
    check(len(ci) == 1, f"one ci red alert line (got {len(ci)})")
    check(bool(ci) and "004e3a9e5b" in ci[0], "the alert names the first red commits")


def case_labelled_flaky_first_red_stops_counting(root: Path) -> None:
    out = run(root, W51, labels=write_labels(root, {"96558d4e006cd08c810a49044422abc293d13919": "flaky"}))
    s = state(root)
    check(out.returncode == 0 and s["last_7_days"]["ci_red"] == 6,
          f"a labelled flaky first red drops its run: 7 -> 6 (got {s['last_7_days']['ci_red']})")
    lab = s["last_7_days"]["detail"]["ci_red_labelled"]
    check(len(lab) == 1 and lab[0]["class"] == "flaky", f"the run is listed as labelled flaky ({lab})")


def case_continuation_run_follows_its_first_red(root: Path) -> None:
    # 2026-12-12: 004e3a9e went red, fd1de075 ran next on main and failed on the
    # same break. Labelling the first red commit must take both runs out.
    run(root, W51, labels=write_labels(root, {"004e3a9e5bf8f7d1cfbf5cf903a74a27c9dfa2fd": "flaky"}))
    s = state(root)
    heads = {r["head"]: r["first_red"] for r in s["last_7_days"]["detail"]["ci_red_labelled"]}
    check(s["last_7_days"]["ci_red"] == 5, f"both runs of the 12-12 streak drop: 7 -> 5 (got {s['last_7_days']['ci_red']})")
    check(heads.get("fd1de07515") == "004e3a9e5b", f"fd1de075's red is attributed to 004e3a9e ({heads})")


def case_classified_seven_leave_two_under_min_sample(root: Path) -> None:
    out = run(root, W51, labels=PROD_LABELS)
    s = state(root)
    check(out.returncode == 0 and s["last_7_days"]["ci_red"] == 2,
          f"with review-outcome-labels.json 2 of 7 count (got {s['last_7_days']['ci_red']})")
    check("ci_red" not in s["worse"], f"2 is under the minimum sample of 3, not worse ({s['worse']})")
    check(not any("ci red" in line for line in alerts(root)), "no ci red alert under the minimum sample")


def case_sustained_miss_files_again_next_week(root: Path) -> None:
    run(root, W51)
    run(root, "2026-12-17T12:00:00Z")                     # same ISO week (W51)
    ci = [line for line in alerts(root) if "ci red" in line]
    check(len(ci) == 1, f"one ci red alert per week, not per run (got {len(ci)})")
    out = run(root, "2026-12-21T07:30:00Z")               # Monday, W52: still worse
    ci = [line for line in alerts(root) if "ci red" in line]
    check(out.returncode == 0 and "ci_red" in state(root)["worse"], "the miss is still worse a week later")
    check(len(ci) == 2, f"a sustained miss files a second alert the next week (got {len(ci)})")
    check(state(root)["alerted"].get("ci_red") == "2026-W52", f"alert marker moves to W52 ({state(root)['alerted']})")


def case_fix_forwards_reported_never_alerted(root: Path) -> None:
    run(root, W51)
    s = state(root)
    check(s["last_7_days"]["fix_forwards"] > 0, f"fix_forwards measured ({s['last_7_days']['fix_forwards']})")
    check("fix_forwards" not in s["worse"] and not any("fix forwards" in a for a in alerts(root)),
          "fix_forwards never alerts")


def case_rca_cites(root: Path) -> None:
    rca = root / "rca"
    rca.mkdir(exist_ok=True)
    (rca / "rca-in-window-2026-12-15.md").write_text("Root cause: PR #1111 merged red.\n")
    (rca / "rca-no-pr-2026-12-14.md").write_text("No pull request named here.\n")
    (rca / "rca-old-2026-11-01.md").write_text("Cites #1111 but is dated outside both windows.\n")
    # #754 merged 2026-11-12: a month-old number is another repo's PR as often as ours.
    (rca / "rca-stale-pr-2026-12-16.md").write_text("Cites PR 754, merged a month before.\n")
    run(root, W51)
    d = state(root)["last_7_days"]
    check(d["rca_cites"] == 1 and d["detail"]["rcas"] == ["rca-in-window-2026-12-15.md"],
          f"one dated RCA citing a merged PR ({d['detail']['rcas']})")


def case_unreadable_source_exits_1(root: Path) -> None:
    out = run(root, W51, runs=root / "missing.json")
    check(out.returncode == 1 and "COULD NOT READ" in out.stderr, f"a missing source exits 1 (got {out.returncode})")
    check(not (root / "state" / "review-outcome-watch.json").exists(), "and judges nothing")


def case_missing_rca_dir_or_labels_exits_1(root: Path) -> None:
    # PR #1326 review r1, major: a missing RCA folder read as 0 RCAs and exited 0.
    out = run(root, W51, extra=["--rca-dir", str(root / "no-such-rca")])
    check(out.returncode == 1 and "COULD NOT READ" in out.stderr, f"a missing RCA folder exits 1 (got {out.returncode})")
    out = run(root, W51, labels=root / "no-such-labels.json")
    check(out.returncode == 1 and "COULD NOT READ" in out.stderr, f"a missing labels file exits 1 (got {out.returncode})")
    check(not (root / "state" / "review-outcome-watch.json").exists(), "and neither judges anything")


def case_who_found_the_major(root: Path) -> None:
    """Four heads read by two; and rows that say nothing: another week, no tools, two heads."""
    d = reviews(root)
    kimi, claude = "bedrock_review: us.moonshotai.kimi-k3.1 ran 9 commands\n\n", "Review.\n"
    codex = "OpenAI Codex v0.153.4\nFINDINGS:\nseverity|one-sentence claim|file:line\nEND FINDINGS\n"
    major, minor = "major|wrong|a.py:3\n", "minor|a word|a.py:3\n"

    def read(second: bool, pr: int, who: str, rows: str, day: str = "20261212", **row) -> None:
        folder, name = d / "codex" if second else d, f"o_r__pr-{pr}-{day}-120000.md"
        (folder / name).write_text(f"{who}FINDINGS:\n{rows}END FINDINGS\n")
        with open(folder / ".work-rounds.jsonl", "a") as fh:
            fh.write(json.dumps(dict({"slug": "o/r", "pr": pr, "head": f"{pr}" * 8, "review": name, "tools": True}, **row)) + "\n")

    for pr, first, second in ((11, major, major), (12, major, minor), (13, "", "blocker|x|b:1\n"), (14, minor, "")):
        read(False, pr, kimi, first)
        read(True, pr, claude, second)
    read(False, 15, codex, minor)
    with open(d / "o_r__pr-15-20261212-120000.md", "a") as fh:   # later_round_drop_apply writes such a note
        fh.write("\nDROPPED BY THE PARSER (ASK-6756): 1 finding(s) removed before the verdict.\n    dropped: major|old|z.sh:9\n")
    read(True, 15, claude, "")
    read(False, 16, kimi, major, day="20261201")
    read(True, 16, claude, "", day="20261201")
    read(False, 17, kimi, major, tools=False)
    read(True, 17, claude, "")
    read(False, 18, kimi, major)
    read(True, 18, claude, "", head="moved")
    read(False, 19, kimi, "")
    read(True, 19, claude, "")
    (d / "codex" / "o_r__pr-19-20261212-120000.md").write_text("cut off")
    read(False, 20, codex, "")
    read(True, 20, claude, "")
    (d / "o_r__pr-20-20261212-120000.md").write_text(codex + "tokens used\n")   # stopped before its answer
    read(False, 23, kimi, "")
    read(True, 23, claude, "")
    (d / "o_r__pr-23-20261212-120000.md").write_text(kimi + "FINDINGS:\nEND FINDINGS\nFINDINGS:\nmajor|cut")
    read(False, 21, claude, "")
    read(False, 22, claude, "")
    (d / "o_r__pr-22-20261212-120000.md.codex-primary-failed").write_text("out of credits")
    (root / "review-seats-health.log").write_text(
        "2026-12-01 codex:primary rc=1 PR 1: old\n2026-12-10 codex:primary rc=1 PR 1: the eighth day\n2026-12-12 codex:primary rc=1 PR 2: out of credits\n"
        "2026-12-13 codex:primary rc=1 PR 3: out of credits\n2026-12-13 codex:secondary rc=1 PR 3: limit\n")
    out = run(root, W51)
    got = state(root).get("readers")
    want = {"pairs": {"kimi then claude": {"heads": 4, "only_first": 1, "only_second": 1, "both": 1},
                      "codex then claude": {"heads": 1, "only_first": 0, "only_second": 0, "both": 0}},
            "unreadable": 3, "forced_to_claude": ["o/r#21"], "seats_down": {"codex:primary": 2, "codex:secondary": 1}}
    check(got == want, f"who found the major, per pair of readers, and the seats that were down: {got}")
    check('"kimi then claude"' in out.stdout and out.returncode == 0, "the daily line says it")
    check(not any("kimi" in line for line in alerts(root)), "and nobody gets a ticket for it")


def case_no_ledger_is_no_answer(root: Path) -> None:
    out = run(root, W51, extra=["--reviews-dir", str(root / "gone")])
    check(out.returncode == 1 and "COULD NOT READ" in out.stderr, "a ledger that is not there is an error, not zero heads")


def case_old_head_argument_still_runs(root: Path) -> None:
    out = run(root, W51, extra=["--head", "sana/ask-6627-rollout"])
    check(out.returncode == 0 and state(root)["mode"] == "rolling", "a stale plist's --head runs the rolling loop")


# ---- nightly_red (ASK-7794) ------------------------------------------------
# runs-schedule.json: captured `gh run list --branch main --event schedule`,
# 2026-11-01 to 2026-12-21. Nightly gates failed 12-12..12-20 after a green 12-11;
# Heartbeat (many runs a day) failed once and is otherwise green.
SCHED = ["--schedule-runs-json", str(FX / "runs-schedule.json")]
W52 = "2026-12-21T07:30:00Z"


def case_nightly_red_streak_files_once_per_workflow(root: Path) -> None:
    out = run(root, W52, labels=PROD_LABELS, extra=SCHED)
    check(out.returncode == 0, f"exits 0 (got {out.returncode}: {out.stderr[-300:]})")
    s = state(root)
    rows = {r["workflow"]: r for r in s["nightly_red"]}
    check(set(rows) == {"Nightly gates"}, f"only Nightly gates is a red streak, not Heartbeat ({sorted(rows)})")
    check(rows.get("Nightly gates", {}).get("nights") == 9, f"red 12-12..12-20 = 9 nights ({rows})")
    check(s["status"] == "worse", f"a nightly red streak makes the loop read worse (got {s['status']})")
    lines = [a for a in alerts(root) if "scheduled workflow Nightly gates" in a]
    check(len(lines) == 1 and "40945d01" in lines[0], f"one alert naming the first red commit ({lines})")
    run(root, "2026-12-21T12:00:00Z", labels=PROD_LABELS, extra=SCHED)  # same ISO week
    lines = [a for a in alerts(root) if "scheduled workflow Nightly gates" in a]
    check(len(lines) == 1, f"once per workflow per week, not per run (got {len(lines)})")


def case_green_night_ends_the_streak(root: Path) -> None:
    # 12-10 red, 12-11 green: on 12-11 there is no streak; on 12-12 one red night
    # is under the minimum of 2. Neither may alert.
    for now in ("2026-12-11T12:00:00Z", "2026-12-12T12:00:00Z"):
        run(root, now, labels=PROD_LABELS, extra=SCHED)
        check(state(root)["nightly_red"] == [], f"no nightly red at {now} ({state(root)['nightly_red']})")
    check(not any("scheduled workflow" in a for a in alerts(root)), "and no nightly alert")


def case_two_dates_one_evening_is_not_a_streak(root: Path) -> None:
    # PR #1336 review r1: two failures 6 hours apart across UTC midnight are two
    # dates and one bad evening. A green run, then 21:00 and 03:00 red, must not alert.
    rows = [{"conclusion": c, "createdAt": t, "workflowName": "Heartbeat", "event": "schedule",
             "headSha": "a" * 40, "databaseId": i}
            for i, (c, t) in enumerate([("success", "2026-12-20T20:00:00Z"), ("failure", "2026-12-20T21:00:00Z"),
                                        ("failure", "2026-12-21T03:00:00Z")])]
    fx = root / "sched.json"
    fx.write_text(json.dumps(rows))
    run(root, W52, labels=PROD_LABELS, extra=["--schedule-runs-json", str(fx)])
    check(state(root)["nightly_red"] == [], f"6 hours across midnight is not 2 nights ({state(root)['nightly_red']})")


def case_unreadable_schedule_source_exits_1(root: Path) -> None:
    out = run(root, W52, extra=["--schedule-runs-json", str(root / "missing.json")])
    check(out.returncode == 1 and "COULD NOT READ" in out.stderr, f"a missing schedule source exits 1 (got {out.returncode})")


def case_a_long_window_is_read_a_week_at_a_time(root: Path) -> None:
    # ASK-7886: 1000 push runs in 42 days hit GitHub's cap and the loop went blind.
    import importlib.util
    from datetime import date
    spec = importlib.util.spec_from_file_location("row", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    asked = []

    def page(created):
        asked.append(created)
        return [{"databaseId": created}, {"databaseId": "same"}]

    rows = mod.week_pages(date(2026, 12, 1), date(2026, 12, 16), page)
    check(asked == ["2026-12-01..2026-12-07", "2026-12-08..2026-12-14", "2026-12-15..2026-12-16"],
          f"every day is asked for once, a week at a time: {asked}")
    check(len(rows) == 4, f"all pages are kept and a repeated run counts once: {len(rows)}")


def case_two_misses_switch_the_sonnet_trial_off(root: Path) -> None:
    """ASK-3829 S5. #1111 and #1136 were the first red commit of a streak on main, #887 was reverted."""
    folder, table = reviews(root), root / "routing.json"

    def count(start: str, by: dict[int, str], labels: Path | None = None, now: str = W51) -> dict:
        for old in folder.glob("*.verdict.json"):
            old.unlink()
        for pr, model in by.items():
            (folder / f"assafkip_kipi-system__pr-{pr}.verdict.json").write_text(json.dumps({"reviewed_by": model}))
        table.write_text(json.dumps({"jobs": {"review": {"trial": {
            "model": "claude-sonnet-5-6", "start": start, "max_misses": 2, "window_merges": 30}}}}))
        out = run(root, now, labels=labels, extra=["--routing", str(table)])
        check(out.returncode == 0, f"the run ends well: {out.stderr[-200:]}")
        return json.loads((root / "state" / "review-trial.json").read_text())

    s, opus = "claude-sonnet-5-6", "claude-opus-5-6"
    one = count("2026-12-11", {1111: s, 1136: opus, 1089: s})
    check(one["off"] is False and [m["pr"] for m in one["misses"]] == [1111], f"one miss leaves it on, a read by Opus is no miss: {one}")
    shas = {p["number"]: p["mergeCommit"]["oid"] for p in json.loads((FX / "prs-merged.json").read_text())}
    flaky = write_labels(root, {shas[1111]: "flaky"})
    check(count("2026-12-11", {1111: s, 1136: s}, flaky)["off"] is False, "a red run labelled flaky is no miss")
    check(count("2026-12-13", {1111: s, 1136: s})["off"] is False, "a merge before the start is not counted")
    two = count("2026-12-11", {1111: s, 1136: s})
    check(two["off"] is True and two["read"] == 2, f"two misses switch it off: {two}")
    said = [a for a in alerts(root) if "trial" in a]
    check(len(said) == 1, f"and one line is filed: {said}")
    later = count("2026-12-11", {}, now="2026-12-24T00:00:00Z")
    check(later["off"] is True and len([a for a in alerts(root) if "trial" in a]) == 1, "it stays off, and is said once")
    check(count("2026-12-12", {})["off"] is False, "a new start is a new trial")
    check([m["pr"] for m in count("2026-11-26", {887: s})["misses"]] == [887], "a reverted PR is a miss")
    (root / "state" / "review-trial.json").write_text("{cut")
    out = run(root, W51, extra=["--routing", str(table)])
    check(out.returncode == 1 and (root / "state" / "review-trial.json").read_text() == "{cut",
          "an unreadable count is an error, never a fresh start")


def main() -> int:
    print("test_review_outcome_watch.py")
    for case in (case_replay_reads_worse_on_ci_red, case_labelled_flaky_first_red_stops_counting,
                 case_continuation_run_follows_its_first_red, case_classified_seven_leave_two_under_min_sample,
                 case_sustained_miss_files_again_next_week, case_fix_forwards_reported_never_alerted,
                 case_rca_cites, case_unreadable_source_exits_1, case_missing_rca_dir_or_labels_exits_1,
                 case_old_head_argument_still_runs, case_who_found_the_major, case_no_ledger_is_no_answer,
                 case_nightly_red_streak_files_once_per_workflow,
                 case_green_night_ends_the_streak, case_two_dates_one_evening_is_not_a_streak,
                 case_unreadable_schedule_source_exits_1, case_a_long_window_is_read_a_week_at_a_time,
                 case_two_misses_switch_the_sonnet_trial_off):
        with tempfile.TemporaryDirectory() as tmp:
            case(Path(tmp))
    print(f"\n{'FAIL' if FAILS else 'PASS'}: {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
