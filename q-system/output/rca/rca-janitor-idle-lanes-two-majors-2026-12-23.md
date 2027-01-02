# RCA: The second review of the idle-folder rule found two more ways it takes a folder that is still wanted

**Date:** 2026-12-23
**Trigger:** the delta review of ASK-7790 part three came back with 2 majors, after a first round with 1 blocker and 6 majors.
**Surface-fix commit:** "A folder somebody still wants stays", branch sana/ask-7790-scratch
**Structural-fix commit:** the same commit
**Ticket:** ASK-7790
**Earlier RCA:** `rca-janitor-lists-what-is-unsafe-2026-12-22.md`

Problem-class: C15
Whole fix: a folder inside an open session goes when it is idle and saved, and "somebody still wants it" is asked in one way by every rule: one marker function that looks in the folder and in every folder above it, and one command check that sees the folder's name as a word. The live number: MB in idle folders of open sessions, about 7,700 in session 356927675798 on 2026-12-23.

## What happened

The rule `scratch-released` got an automatic half: a folder in an open session's scratchpad goes after 3 idle hours, and what only it holds is saved first. The first review found places where the content was judged wrongly, and that part was replaced. The second review read only the change. It found no lost content. It found two cases where the folder was still wanted: a running program uses it, or the owner put a keep marker on the scratchpad.

## Surface symptom

From the reviewer's probes, on a made scratchpad:

```
http.server -d site | process alive: True | folder there: False {'delete': 1}
word: -C site       | process alive: True | folder there: False {'delete': 1}
control: site/w.py  | process alive: True | folder there: True {'skip-in-use': 1}
marker in scratchpad through b'2026-12-26' | lane there: False {'delete': 1}
```

## Surface root cause

- `released_scratch_gate` looked for `name/` in the command lines. `-d site` has no slash.
- The same gate asked `keep_marker` for the folder only, not for the scratchpad above it.

## Structural root cause

### Root cause #1: each rule asked "does somebody still want this?" in its own way
type: code-defect

The marker had three readers and three scopes. The ended-session rule asked the scratchpad and its children. The orphan rule asked the tree and every folder above. The idle rule asked the folder alone. The orphan rule got its upward walk in the same pass that left the idle rule without one. The walk was written inside the gate, so no other gate could get it.

### Root cause #2: a test that read the whole machine shaped the check
type: missing-test

The first form of the command check did see a bare word. At 9:32 AM its test failed for a folder named `r`, with the reason "a command running in the folder above names it". The command list covers every process on this Mac, and the test expected that no other process has the word `r`. The check was narrowed to `r/`, and the test went green. The accident was in the test's name for the folder, and the check paid for it. No test held the forms `-d name` and `-C name`.

The same cause refused the commit of this fix. Every test used one fixed session number, and a parallel worker that named it made another test's session look live. One process with that number in its command turned the test red each time. Each test process now has its own number.

### Root cause #3: a limit was added from a note, not from the code
type: process

The store cap was built because a working note said PR 1505 leaves the reaper's 500 MB cap alone. PR 1505 removes it. The new code read the key with a default of 500, so it would have kept the cap alive for scratch folders after the merge. It cut the dry run from 6.11 GB to 2.70 GB.

## Is the whole fix already built?

No. `orphan_archived_gate` holds the upward walk, inside the gate. `session_ended_gate` reads two levels. Control term: `def keep_marker` matches once in `disk_janitor.py`, and `def kept_until` matches nowhere before this change.

## Verification

Before the fix, from the reviewer's run on sha1 48eea322: the four lines above, two of them with the folder gone under a live process, one with the folder gone under a marker.

The effect of the cap, from the two dry runs, compared target by target:

```
dry3 6.11 GB, dry4 2.70 GB
  154   2961.5 MB  ('scratch-released', 'skip-store-full')
   12    235.7 MB  ('claude-session-scratch', 'skip-store-full')
    3    194.3 MB  ('systmp-ticket-scratch', 'skip-store-full')
```

The two tests, on the commit before the fix (d4ec0c77b) and on the fix:

```
red rc=1    FAILED (failures=4)   name='site', 'tree', 'diropt', and the marker: [False, False] != [True, True]
green rc=0  Ran 5 tests in 2.866s  OK
```

Still to come: the dry run without the cap, after PR 1505 is merged.

## Contributing factors

- The first review looked at what is lost. "Still in use" got one claim in the second brief and none in the first.
- The dry run lists what goes. It cannot show that a program needs a folder, because no process on the machine had that form at that moment.

## Fixes shipped

- Surface fix: the name counts as a word, with or without a slash. A name that matches by accident keeps the folder.
- Structural fix: one function for the keep marker, used by both gates. The store cap goes out.

## Recurrence

<!-- rca-recurrence-skip -->

The earlier RCA is about content that was lost. No content was lost here.

## Action items

- [x] Remove the store cap, its tests and its break. Owner: Sana, ASK-7790. Type: code
- [x] One test with `-d name` and `-C name`, red before the fix. The folder that must go has a name no other process can hold. Owner: Sana, ASK-7790. Type: test
- [x] One test with the marker on the scratchpad, red before the fix. Owner: Sana, ASK-7790. Type: test
- [x] One shared function for the keep marker. Owner: Sana, ASK-7790. Type: code
- [ ] A dry run with the config as it is after PR 1505. Owner: Sana, ASK-7790. Type: gate

## Lessons

- When a test fails because of the machine around it, change the test. Narrowing the check hides the case it was right about.
- Read the open PR before building against what it will leave behind.
