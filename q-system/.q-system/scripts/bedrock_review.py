#!/usr/bin/env python3
"""bedrock_review.py -- one review (or a reachability probe) on a Bedrock model (ASK-7393).

RULE-2026-12-19-ROUTE puts Kimi K3.1 on Bedrock third in the review chain, after the
two Codex logins. This is how that link runs. fleet-run.sh is its only caller.

    bedrock_review.py review --model us.moonshotai.kimi-k3.1 --prompt-file F [--context-dir D]
    bedrock_review.py probe  --model us.amazon.ergo-1.0

review prints the model's text on stdout, exit 0. The text is judged by the same
review_is_usable the other engines go through, so this file never decides a verdict.
probe sends a one-word turn and exits 0 when the model answered, 75 when it did not.

WHY CONVERSE AND NOT OPENCODE: Kimi through `opencode run` returned "The provided
request is not valid" on 2026-12-19, while `aws bedrock-runtime converse` on the
same profile answered. WHY THE AWS CLI AND NOT BOTO3: boto3 is not installed on the
fleet's python, and the CLI is (aws-cli 2.34); a new dependency is a new way to break.

WHY THE CONTEXT IS INLINED: the Converse call has no tools, so it cannot open
pr.diff the way Codex and Claude do. The PR context the reviewer fetched is
appended to the prompt, capped, and a cut says so in the text so the model knows.

Profile and region come from model-routing.json (model_route.py bedrock), never a
literal here. Test seam: KIPI_AWS_BIN (a fake aws that records its input).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Kimi K3.1's window is far larger; the cap keeps one huge generated diff from
# turning a review into a timeout. Measured: the largest pr.diff in
# ~/.config/kipi/pr-reviews context dirs this month was under 300 KB.
CONTEXT_CAP = 400_000
# pr.txt is `gh pr view`: the title and description, so Kimi can judge the change
# against its stated goal (PR #1281 round 1, major). Kimi has no file tools, so
# repository files beyond the diff never reach it; that limit is why fleet-run.sh
# gives this seat text-only changes and refuses code (ASK-7844).
CONTEXT_FILES = ("pr.txt", "pr.files", "pr.diff")
EXIT_UNREACHABLE = 75


def _bedrock() -> tuple[str, str]:
    r = subprocess.run([sys.executable, str(HERE / "model_route.py"), "bedrock"],
                       capture_output=True, text=True)
    if r.returncode != 0 or len(r.stdout.split()) != 2:
        raise RuntimeError("model_route.py has no routes.bedrock row: " + r.stderr.strip()[:200])
    profile, region = r.stdout.split()
    return profile, region


# THE PROMPT IS WRITTEN FOR A REVIEWER WITH TOOLS (ASK-7446). Codex can run the
# tests it asks for; Kimi on Converse cannot. On 2026-12-19 Kimi answered PRs
# #1288, #1289 and chief #680 with one sentence ("I'll inspect ... run the tests")
# and stopped, so every Codex outage fell to the degraded Opus seat. This
# preamble goes first so the instructions below it read as context, not steps.
NO_TOOLS_PREAMBLE = (
    "You are reviewing a text-only change and you have NO tools: you cannot run "
    "commands, run tests, or open files. Everything you can see is in this message. "
    "Where the instructions below ask you to run or open something, judge from the "
    "inlined PR text instead and say what you could not verify. Do not describe a "
    "plan or what you will do. Write the complete review now, in the exact output "
    "format the instructions require, including the VERDICT line and, last, the FINDINGS block.\n\n"
)


def build_prompt(prompt: str, context_dir: str | None) -> str:
    prompt = NO_TOOLS_PREAMBLE + prompt
    if not context_dir:
        return prompt
    parts, used = [prompt], 0
    for name in CONTEXT_FILES:
        f = Path(context_dir) / name
        if not f.is_file():
            continue
        body = f.read_text(errors="replace")
        room = CONTEXT_CAP - used
        if room <= 0:
            parts.append(f"\n\n=== {name}: OMITTED, the inline context cap of {CONTEXT_CAP} chars was reached ===")
            continue
        cut = len(body) > room
        body = body[:room]
        used += len(body)
        parts.append(f"\n\n=== {name} (inlined by bedrock_review.py; you have no file tools) ===\n{body}")
        if cut:
            parts.append(f"\n=== {name} CUT at {CONTEXT_CAP} chars total; review only what is shown and say so ===")
    return "".join(parts)


def converse(model: str, text: str, max_tokens: int, timeout: int) -> str:
    profile, region = _bedrock()
    req = {"modelId": model,
           "messages": [{"role": "user", "content": [{"text": text}]}],
           "inferenceConfig": {"maxTokens": max_tokens}}
    aws = os.environ.get("KIPI_AWS_BIN", "aws")
    # A file, not argv: a 400 KB diff on a command line hits ARG_MAX.
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(req, fh)
        req_path = fh.name
    try:
        r = subprocess.run([aws, "bedrock-runtime", "converse", "--profile", profile,
                            "--region", region, "--cli-input-json", f"file://{req_path}",
                            "--output", "json",
                            # The CLI's own read timeout is 60 s. A full review with the
                            # NO_TOOLS_PREAMBLE writes for longer and was cut by it
                            # (ASK-7446, measured on PR #1289); our subprocess timeout
                            # is the real bound.
                            "--cli-read-timeout", str(timeout)],
                           capture_output=True, text=True, timeout=timeout)
    finally:
        os.unlink(req_path)
    if r.returncode != 0:
        raise RuntimeError(f"converse exited {r.returncode}: {r.stderr.strip()[:300]}")
    out = json.loads(r.stdout)
    blocks = ((out.get("output") or {}).get("message") or {}).get("content") or []
    return "".join(b.get("text", "") for b in blocks)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="verb", required=True)
    r = sub.add_parser("review")
    r.add_argument("--model", required=True)
    r.add_argument("--prompt-file", required=True)
    r.add_argument("--context-dir")
    r.add_argument("--timeout", type=int, default=1800)
    p = sub.add_parser("probe")
    p.add_argument("--model", required=True)
    p.add_argument("--timeout", type=int, default=60)
    a = ap.parse_args(argv)
    try:
        if a.verb == "probe":
            # 512, not 8: Kimi and Ergo answer with a reasoning block first, and a budget
            # too small for it comes back "The provided request is not valid" -- the same
            # words opencode printed, measured 2026-12-19 (8 refused, 512 and 16000 answered).
            converse(a.model, "Reply with the single word OK.", 512, a.timeout)
            return 0
        text = build_prompt(Path(a.prompt_file).read_text(errors="replace"), a.context_dir)
        answer = converse(a.model, text, 16000, a.timeout)
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"bedrock_review: {a.model} did not answer: {exc}", file=sys.stderr)
        return EXIT_UNREACHABLE
    if not answer.strip():
        print(f"bedrock_review: {a.model} answered with no text", file=sys.stderr)
        return EXIT_UNREACHABLE
    print(answer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
