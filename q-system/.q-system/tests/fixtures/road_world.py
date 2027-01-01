"""One ticket and one pull request for the whole road, for tests that run the real scripts (ASK-3829).

The real converge.sh with its own carry, linear-worker.sh, prd_road.py and issue_runner.py run against a
fixture Linear and one_pr_gh.py. Stand-ins: the builder, and the model behind a read. The real
pr-review-agent.sh runs only for a head that moved without new code; the mode `on` has one, after the order closed.
KIPI_SCRIPTS_UNDER_TEST names the scripts of another tree, for a run against older code.
"""
import contextlib
import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent   # tests/fixtures
SCRIPTS = Path(os.environ.get("KIPI_SCRIPTS_UNDER_TEST") or HERE.parents[1] / "scripts")
ROAD = SCRIPTS.parents[2] / "plugins/kipi-dsse/scripts/prd_road.py"
ORDER, BRANCH = ".prd-os/issues/ASK-811.md", "sana/ask-811"
TICKET = "## Definition of Ready\n- **Files:** `tool.txt`\n- **Check:** `bash check.sh`\n- **Outcome:** the tool is built\n"
BUILDER = """while [ $# -gt 1 ]; do [ "$1" = "--dir" ] && dir="$2"; shift; done
echo build >> "$ONE_PR/builds"; [ ! -f "$ONE_PR/crash" ] || { echo "some tool error"; exit 1; }
n=$(grep -c . "$ONE_PR/builds"); for last; do :; done; printf '%s' "$last" > "$ONE_PR/prompt-$n"
[ ! -f "$ONE_PR/answers" ] || PROMPT="$ONE_PR/prompt-$n" BUILD=$n TREE="$dir" bash -e "$ONE_PR/answers" || exit 1
[ -f "$ONE_PR/no-edit" ] || { echo built; cat "$ONE_PR/edit" 2>/dev/null; } > "$dir/tool.txt"; true"""
# A read is answered here, as a model would. A head that moved without new code goes to the real reviewer.
# A file second-says makes every approval wait for a second reader, one word a start: approve, refuse, die, slow (approves once a file go is there).
# It answers once the worker has seen the open verdict, at the latest after 3 seconds, and stays until the worker has looked again:
# the worker looks at the verdict first and at the process after it, so an early end was read as a second death (ASK-8014).
SECOND = """rec="$KIPI_STATE_DIR/pr-reviews/o_kipi-system__pr-7.verdict.json"; head="$1"; word="$(sed -n 1p "$ONE_PR/second-says")"; sed -i.bak 1d "$ONE_PR/second-says"
asked() { grep -c "commits/$head/statuses" "$ONE_PR/gh.calls"; }
looked() { for _ in $(seq 30); do [ "$(asked)" = "$n" ] || return 0; sleep 0.1; done; return 1; }
n=$(asked); echo read >> "$ONE_PR/seconds"; met=""; ! looked || met=1; [ "$word" != slow ] || for i in $(seq 120); do [ ! -f "$ONE_PR/go" ] || break; sleep 1; done
post() { gh api -X POST "repos/o/kipi-system/statuses/$head" -f state="$1" -f context=kipi/reviewer-approved -f description="$2" -f target_url="https://github.com/o/kipi-system/pull/7#issuecomment-$3"; n=$(asked); [ -z "$met" ] || looked; }
case "$word" in
  approve|slow) post success "risk: reviewer + second signal: APPROVE" "$(grep -c . "$ONE_PR/reads")" ;;
  refuse) printf '## Verdict: REQUEST CHANGES\\nFINDINGS:\\nmajor|the second reader sees a fault|tool.txt:1\\nEND FINDINGS\\n' > "$ONE_PR/comment-90"
    python3 -c 'import json,sys; p=sys.argv[1]; d=json.load(open(p)); d["verdict"]="REQUEST CHANGES"; json.dump(d,open(p,"w"))' "$rec"
    post failure "risk hold: second seat said REQUEST CHANGES at this head; rework from its findings" 90 ;;
esac"""
START_SECOND = """stamp="$KIPI_STATE_DIR/risk-second-seat/o/kipi-system__pr-7.$head"; mkdir -p "${stamp%/*}"
start_second() { python3 -c 'import os, sys; os.setsid(); os.execvp("bash", ["bash", *sys.argv[1:]])' "$ONE_PR/bin/pr-review-agent.sh" "$head" >/dev/null 2>&1 </dev/null & echo "{\\"pid\\": $!, \\"starts\\": $1}" > "$stamp"; }
case " $* " in *" --gate-only "*)
  if grep -q '"starts": 1' "$stamp"; then start_second 2; exit; fi
  python3 -c 'import json,sys; p=sys.argv[1]; d=json.load(open(p)); d.update(verdict="", verdict_from="second-seat", demoted_at="2026-12-29T01:00:00Z"); json.dump(d,open(p,"w"))' "$rec"
  gh api -X POST "repos/o/kipi-system/statuses/$head" -f state=pending -f context=kipi/reviewer-approved -f description="risk hold: second seat died twice at this head with no verdict; cap-ladder.py takes this PR"; exit ;;
esac
"""
REVIEWER = """. "$SCRIPTS/pr-verdict-lib.sh"; head="$(gh pr view 7 --json headRefOid -q .headRefOid)"
rec="$KIPI_STATE_DIR/pr-reviews/o_kipi-system__pr-7.verdict.json"; old="$(head_sha_from_record "$rec")"
""" + START_SECOND + """git -C "$KIPI_SKEL" fetch -q origin
if [ -n "$old" ] && [ "$old" != "$head" ] && git -C "$KIPI_SKEL" diff --quiet "$old" "$head" -- . ':!.prd-os'; then exec bash "$SCRIPTS/pr-review-agent.sh" "$@"; fi
echo read >> "$ONE_PR/reads"; md="${rec%.verdict.json}-20261229-00000$(grep -c . "$ONE_PR/reads").md"; mkdir -p "${rec%/*}"
n=$(grep -c . "$ONE_PR/reads"); v=APPROVE; st=success; [ ! -f "$ONE_PR/refuse-$n" ] || { v="REQUEST CHANGES"; st=failure; }
d="$v"; [ "$v" != APPROVE ] || [ ! -s "$ONE_PR/second-says" ] || { st=pending; d="risk hold (high review_gate: no second seat on this head): APPROVE"; }
{ echo FINDINGS:; cat "$ONE_PR/refuse-$n" 2>/dev/null; printf 'END FINDINGS\\nVERDICT: %s\\n' "$v"; } > "$md"; { echo "## Verdict: $v"; cat "$md"; } > "$ONE_PR/comment-$n"
printf '{"pr": 7, "issue": "ASK-811", "verdict": "'"$v"'", "usable": true, "degraded": false, "head_sha": "%s", "review": "%s"}' "$head" "$md" > "$rec"
gh api -X POST "repos/o/kipi-system/statuses/$head" -f state=$st -f context=kipi/reviewer-approved -f description="$d" \\
  -f target_url=https://github.com/o/kipi-system/pull/7#issuecomment-$n
[ "$st" != pending ] || start_second 1"""
# The real prd_road.py. A file seal-says holds the exit codes of the next seals instead.
SEAL = f"""import json, os, subprocess, sys
says, codes = os.path.join(os.environ["ONE_PR"], "seal-says"), []
if sys.argv[1] == "seal" and os.path.exists(says):
    codes = open(says).read().split()
if codes:
    open(says, "w").write(" ".join(codes[1:]))
    print(json.dumps({{"result": {{2: "usage", 3: "refused", 75: "machine"}}[int(codes[0])], "why": "the case says so"}}))
    sys.exit(int(codes[0]))
sys.exit(subprocess.run([sys.executable, {str(ROAD)!r}, *sys.argv[1:]]).returncode)"""


class Linear(BaseHTTPRequestHandler):
    state, attachments = {"name": "backlog", "type": "backlog"}, []

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        one = {"id": "ASK-811", "identifier": "ASK-811", "title": "Fix the tool", "description": TICKET, "comments": {"nodes": []},
               "state": self.state, "startedAt": "2026-12-01T00:00:00Z", "attachments": {"nodes": self.attachments}, "project": {"name": "kipi-system"},
               "labels": {"nodes": [{"name": "owner:sana"}]}}
        data = ({"teams": {"nodes": [{"id": "t"}]}} if "teams(" in body else {"issue": one} if "issue(" in body else
                {"issues": {"nodes": [one], "pageInfo": {"hasNextPage": False, "endCursor": None}}})
        out = json.dumps({"data": data}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class World:
    def __init__(self, top, port):
        self.top, self.state, self.repo = top, top / "state", top / "kipi-system"
        for folder in ("bin", "home/.config/kipi", "state/pr-reviews", "kipi-system/.prd-os/issues"):
            (top / folder).mkdir(parents=True)
        (top / "home/.config/kipi/pr-reviews").symlink_to(top / "state/pr-reviews")   # where the reviewer writes
        # pr-review-agent.sh waits 3 s between its two reads of the PR head. This head moves only between runs, so that wait alone returns at once (ASK-8014).
        for name, text in {"claude": "exit 0", "true.sh": "exit 0", "opencode": BUILDER, "reviewer": REVIEWER, "pr-review-agent.sh": SECOND,
                           "notify": 'echo "$*" >> "$ONE_PR/pages"',
                           "sleep": '[ "$*" = 3 ] || exec /bin/sleep "$@"'}.items():
            (top / "bin" / name).write_text("#!/usr/bin/env bash\n" + text + "\n")
            (top / "bin" / name).chmod(0o755)
        (top / "bin/gh").symlink_to(HERE / "one_pr_gh.py")
        (top / "seal.py").write_text(SEAL)
        (top / "gh.json").write_text(json.dumps({"branch": BRANCH, "title": "", "statuses": {}, "opened": False}))
        remote = {"expected_remote": "https://github.com/o/kipi-system.git"}
        (top / "registry.json").write_text(json.dumps({"instances": [{"path": str(self.repo), "dispatch": remote}]}))
        (top / "reaper.json").write_text('{"refuse_worktree_below_gb": 0}')
        self.git("init", "-q", "--bare", "-b", "main", top / "origin.git")
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@t")
        self.git("config", "user.name", "t")
        self.git("config", f"url.{top}/origin.git.insteadOf", "https://github.com/o/kipi-system.git")
        self.git("remote", "add", "origin", "https://github.com/o/kipi-system.git")
        for name, text in {".prd-os/config.json": '{"config_schema_version": 1}', "tool.txt": "old\n", "check.sh": '[ ! -f "$ONE_PR/check-red" ] && grep -q built tool.txt\n',
                           ".prd-os/issues/ASK-1.md": "---\nid: ASK-1\nstatus: closed\n---\n",   # so the arm asks spec-merge-gate.py
                           ".gitignore": ".linear-claims.json\n.prd-os/findings/\n.claude/state/\n"}.items():
            (self.repo / name).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", "seed")
        self.git("push", "-q", "-u", "origin", "main")
        hook = top / "origin.git/hooks/pre-receive"
        hook.write_text(f'#!/bin/sh\n[ ! -f "{top}/no-push" ]\n')
        hook.chmod(0o755)
        b = str(top / "bin") + "/"
        self.env = {**os.environ, "PATH": f"{b}:{os.environ['PATH']}", "HOME": str(top / "home"), "ONE_PR": str(top), "SCRIPTS": str(SCRIPTS),
                    "KIPI_SKEL": str(self.repo), "KIPI_TARGET_REPO": str(self.repo), "KIPI_SLUG_REGISTRY": str(top / "registry.json"), "KIPI_STATE_DIR": str(self.state),
                    "KIPI_PRD_ROAD": str(top / "seal.py"), "KIPI_LINEAR_API_URL": f"http://127.0.0.1:{port}/graphql",
                    "KIPI_LINEAR_API_KEY": "fixture", "KIPI_PR_REVIEWER": b + "reviewer", "KIPI_CODEX_RUNNER": b + "true.sh",
                    "KIPI_SECOND_RUNNER_FALLBACK": "", "KIPI_NOTIFY": b + "notify", "KIPI_DOR_DRAFTER": b + "true.sh",
                    "KIPI_OPENCODE_BIN": b + "opencode", "KIPI_BEDROCK_PROBE": "true", "KIPI_FLEET_API_KEYS": "0",
                    "KIPI_AWS_BIN": "/usr/bin/false", "KIPI_ROAD_FLOOR_SECONDS": "0", "KIPI_LAST_VERDICT_POLL": "0.2", "KIPI_WORKTREE_REAPER_CONFIG": str(top / "reaper.json")}
        self.env.pop("KIPI_ROUTE_SEAT", None)

    def git(self, *args):
        done = subprocess.run(["git", "-C", str(self.repo), *map(str, args)], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def run(self, script, *args, road="on"):
        said = self.top / "said"   # a file: a background child of the worker would hold a pipe open
        with said.open("w") as out:
            done = subprocess.run(["bash", str(SCRIPTS / script), *args], cwd=self.repo, env={**self.env, "KIPI_ROAD": road},
                                  stdout=out, stderr=out, timeout=280)
        self.said = said.read_text()
        return done.returncode

    def work(self, **files):
        """One worker run that meets these files; None takes one away. Answers the attempts charged so far."""
        for name, text in files.items():
            path = self.top / name.replace("_", "-")
            path.unlink() if text is None else path.write_text(str(text))
        self.run("linear-worker.sh", "--apply", "--limit", "1")
        path = self.state / "linear-worker-attempts.json"
        return json.loads(path.read_text()).get("ASK-811", {}).get("count", 0) if path.exists() else 0

    def count(self, name, word=""):
        path = self.top / name
        return sum(word in line for line in path.read_text().splitlines()) if path.exists() else 0

    @property
    def armed(self):
        return json.loads((self.top / "gh.json").read_text()).get("armed", False)

    @property
    def head(self):
        return self.git("ls-remote", "origin", BRANCH).split()[0]

    @property
    def closed(self):
        self.git("fetch", "-q", "origin")
        names = self.git("ls-tree", "-r", "--name-only", self.head, ".prd-os/issues").split()
        return ORDER in names and "\nstatus: closed" in self.git("show", f"{self.head}:{ORDER}")


@contextlib.contextmanager
def world(top):
    server = HTTPServer(("127.0.0.1", 0), Linear)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield World(top, server.server_port)
    server.shutdown()
