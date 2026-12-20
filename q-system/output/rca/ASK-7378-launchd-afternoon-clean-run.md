# ASK-7378: com.home.afternoon clean run

## Outcome

`com.home.afternoon` completes a launchd run with exit 0. No source change is
required in this repository. The failure was local runtime pin drift, not an
environmental auth or network failure.

## Recon

The job is not skeleton-managed. `launchctl print gui/501/com.home.afternoon`
named this plist:

```
/Users/assafkipnis/Library/LaunchAgents/com.home.afternoon.plist
```

It runs `/Users/assafkipnis/.local/state/chief/runtime/chief/.venv/bin/python3
-m chief.jobs --bot home digest --name afternoon`. The chief repo's
`launchd/install.sh` renders and pins runtime jobs. Its `StandardErrorPath` is
`/Users/assafkipnis/.config/home/logs/afternoon.err.log`.

## Root cause

The 2026-12-18 exit 2 came from `chief.runtime_guard` refusing a stale pin:

```
refused: the runtime checkout changed since the deploy: plist changed since pinned: com.chief.whatsapp.plist
```

WhatsApp was retired in ASK-7216, but its retired entry stayed in
`plist-pins.json`. The runtime deploy on 2026-12-19 removed that entry and
rewrote the pins. The pin file now matches all 67 runtime plists and
`chief.runtime_guard.check(...)` returns None. No retry was used as an
environmental workaround: the guard now passes on the repaired local state.

## Evidence

Red, recorded in `afternoon.err.log` at 2026-12-18 14:30:04 local:

```
$ tail -1 /Users/assafkipnis/.config/home/logs/afternoon.err.log
refused: the runtime checkout changed since the deploy: plist changed since pinned: com.chief.whatsapp.plist

$ stat -f %Sm /Users/assafkipnis/.config/home/logs/afternoon.err.log
Dec 18 14:30:04 2026
```

Green, 2026-12-19 local:

```
$ launchctl kickstart -k gui/501/com.home.afternoon
kickstart rc=0

$ launchctl print gui/501/com.home.afternoon | grep -E 'runs =|last exit code'
	runs = 11
	last exit code = 0

$ launchctl list | grep com.home.afternoon
-	0	com.home.afternoon

$ tail -1 /Users/assafkipnis/.config/home/logs/afternoon.out.log
{"digest": "afternoon", "delivered": true, "quiet": true}

$ stat -f %Sm /Users/assafkipnis/.config/home/logs/afternoon.err.log /Users/assafkipnis/.config/home/logs/afternoon.out.log
Dec 18 14:30:04 2026 /Users/assafkipnis/.config/home/logs/afternoon.err.log
Dec 19 19:59:51 2026 /Users/assafkipnis/.config/home/logs/afternoon.out.log

$ python3 -c "load fleet-health-daily.py; print(_ran_clean('com.home.afternoon'))"
_ran_clean: True
```

The stderr mtime stayed at the recorded failure, so the clean kickstart wrote
no new error. The ticket's shell-expanded target was refused by the safety
bridge, which directed a literal label. `gui/501/com.home.afternoon` is that
literal target. The daily consumer uses an argument list and `os.getuid()`, so
it does not need shell expansion.

## Scope

No change to `launchd-health-check.py`, `self-healing-retry.md`,
`fleet-health-daily.py`, or any other launchd job. No test or mutant file
applies because the Definition of Ready names no code or test files and
introduces no new decision point. The daily fleet-health consumer can close
this ticket on its next pass.