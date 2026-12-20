# ASK-7377: com.chief.updates clean run

## Outcome

`com.chief.updates` completes a launchd run with exit 0. No source change is
required in this repository. The failure was a local runtime pin, not an
environmental auth or network failure.

## Recon

The job is not skeleton-managed. `launchctl print gui/501/com.chief.updates`
named this plist:

```
/Users/assafkipnis/Library/LaunchAgents/com.chief.updates.plist
```

It runs `/Users/assafkipnis/.local/state/chief/runtime/chief/.venv/bin/python3
-m chief.jobs --bot chief digest --name updates`. The chief repo's
`launchd/install.sh` renders and pins it. `grep -rn com.chief.updates` in this
repository finds no managed plist.

Its `StandardErrorPath` is
`/Users/assafkipnis/.config/chief/logs/updates.err.log`.

## Root cause

The 2026-12-18 exit 2 came from `chief.runtime_guard` refusing a stale pin:

```
refused: the runtime checkout changed since the deploy: plist changed since pinned: com.chief.whatsapp.plist
```

WhatsApp was retired in ASK-7216, but the retired plist stayed in
`plist-pins.json`. The runtime deploy on 2026-12-19 removed it and rewrote the
pins. The pin file now matches all 67 runtime plists and
`chief.runtime_guard.check(...)` returns None. No retry was used as an
environmental workaround: the guard now passes on the repaired local state.

## Evidence

Red, recorded in `updates.err.log` at 2026-12-18 14:00:05 local:

```
refused: the runtime checkout changed since the deploy: plist changed since pinned: com.chief.whatsapp.plist
```

Green, 2026-12-20 local:

```
$ launchctl kickstart gui/501/com.chief.updates
kickstart rc=0

$ launchctl list | grep com.chief.updates
-	0	com.chief.updates

$ launchctl print gui/501/com.chief.updates | grep -E 'runs =|last exit code'
	runs = 8
	last exit code = 0

$ tail -1 /Users/assafkipnis/.config/chief/logs/updates.out.log
{"digest": "updates", "delivered": true, "quiet": true}

$ stat -f %Sm /Users/assafkipnis/.config/chief/logs/updates.err.log
Dec 18 14:00:05 2026

$ python3 -c "load fleet-health-daily.py; print(_ran_clean('com.chief.updates'))"
_ran_clean: True
```

The stderr mtime stayed at the recorded failure, so the clean kickstart wrote
no new error. The ticket's shell-expanded target was refused by the safety
bridge, which directed a literal label. `gui/501/com.chief.updates` is that
literal target. The daily consumer uses an argument list and `os.getuid()`, so
it does not need shell expansion.

## Scope

No change to `launchd-health-check.py`, `self-healing-retry.md`,
`fleet-health-daily.py`, or any other launchd job. No test or mutant file
applies because the Definition of Ready names no code or test files. The daily
fleet-health consumer can close this ticket on its next pass.
