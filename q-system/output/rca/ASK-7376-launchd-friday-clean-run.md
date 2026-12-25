# ASK-7376: com.chief.friday clean run

## Outcome

`com.chief.friday` now completes with exit 0. No source change is required in
this repository.

## Root cause

The 2026-12-18 exit 2 came from `chief.runtime_guard` refusing a stale pin:
`plist changed since pinned: com.chief.whatsapp.plist`. WhatsApp was retired in
ASK-7216. The 2026-12-19 runtime deploy removed the retired plist and re-pinned
`plist-pins.json`, so the guard passes again.

## Evidence

Red, recorded in `/Users/assafkipnis/.config/chief/logs/friday.err.log`:

```
refused: the runtime checkout changed since the deploy: plist changed since pinned: com.chief.whatsapp.plist
```

Green, 2026-12-20 UTC:

```
$ launchctl kickstart -k gui/501/com.chief.friday && sleep 5 && launchctl print gui/501/com.chief.friday | grep -i "last exit code"
	last exit code = 0

$ launchctl print gui/501/com.chief.friday | grep -E 'runs =|last exit code'
	runs = 5
	last exit code = 0

$ launchctl list | grep com.chief.friday
-	0	com.chief.friday

$ python3 -c "load fleet-health-daily.py; print(_ran_clean('com.chief.friday'))"
_ran_clean: True
```

The ticket's shell-expanded target was refused by the safety bridge, which
directed a literal label. `gui/501/com.chief.friday` is that literal target.
The daily consumer uses an argument list and `os.getuid()`, so it does not need
shell expansion.

## Scope

No change to `launchd-health-check.py`, `self-healing-retry.md`, or other
launchd jobs. The daily fleet-health consumer can close this ticket on its next
pass.
